"""The opponent model: a residual convolutional network conditioned on both players' ratings.

Input is the position from the mover's side (see encoding.py) plus the mover's and the
opponent's Lichess ratings. The ratings become a small conditioning vector that scales and shifts
every residual block (FiLM) and also feeds the output layer, so the network can change what it
predicts for a 1200 playing a 1900 differently from a 1900 playing a 1200.

Output: unnormalised scores over the VOCAB move classes. Illegal moves are masked by the caller.
"""
from __future__ import annotations

import torch
from torch import nn
from torch.nn import functional as F

from encoding import VOCAB

RATING_CENTRE, RATING_SCALE = 1500.0, 500.0
FOURIER = (1.0, 2.0, 4.0)
RATING_FEATURES = 2 * (1 + 2 * len(FOURIER)) + 1


def rating_features(mine: torch.Tensor, theirs: torch.Tensor) -> torch.Tensor:
    """RATING_FEATURES (15) numbers: each rating plain and as sines and cosines, and their difference."""
    parts = []
    for rating in (mine, theirs):
        x = (rating.float() - RATING_CENTRE) / RATING_SCALE
        parts.append(x[:, None])
        parts.extend(torch.sin(x[:, None] * k) for k in FOURIER)
        parts.extend(torch.cos(x[:, None] * k) for k in FOURIER)
    parts.append(((mine.float() - theirs.float()) / RATING_SCALE)[:, None])
    return torch.cat(parts, dim=1)


def input_planes(pieces: torch.Tensor, castle: torch.Tensor, ep: torch.Tensor) -> torch.Tensor:
    """17 planes of 8x8: 12 piece planes, 4 castling planes, 1 en passant plane."""
    batch = pieces.shape[0]
    board = F.one_hot(pieces.long(), 13)[..., 1:].permute(0, 2, 1).reshape(batch, 12, 8, 8)
    bits = torch.arange(4, device=pieces.device)
    rights = ((castle.long()[:, None] >> bits) & 1).float()[:, :, None, None].expand(batch, 4, 8, 8)
    target = torch.zeros(batch, 64, device=pieces.device)
    has_ep = ep >= 0
    target[has_ep, 40 + ep[has_ep].long()] = 1.0  # the square the capturing pawn lands on
    return torch.cat([board.float(), rights, target.reshape(batch, 1, 8, 8)], dim=1)


class Block(nn.Module):
    def __init__(self, channels: int, cond_dim: int) -> None:
        super().__init__()
        self.conv1 = nn.Conv2d(channels, channels, 3, padding=1, bias=False)
        self.norm1 = nn.BatchNorm2d(channels)
        self.conv2 = nn.Conv2d(channels, channels, 3, padding=1, bias=False)
        self.norm2 = nn.BatchNorm2d(channels)
        self.film = nn.Linear(cond_dim, 2 * channels)

    def forward(self, x: torch.Tensor, cond: torch.Tensor) -> torch.Tensor:
        h = F.relu(self.norm1(self.conv1(x)))
        h = self.norm2(self.conv2(h))
        scale, shift = self.film(cond).chunk(2, dim=1)
        h = h * (1 + scale[:, :, None, None]) + shift[:, :, None, None]
        return F.relu(x + h)


class OpponentModel(nn.Module):
    def __init__(self, channels: int = 128, blocks: int = 8, cond_dim: int = 64) -> None:
        super().__init__()
        self.cond = nn.Sequential(
            nn.Linear(RATING_FEATURES, cond_dim),
            nn.SiLU(),
            nn.Linear(cond_dim, cond_dim),
            nn.SiLU(),
        )
        self.stem = nn.Sequential(nn.Conv2d(17, channels, 3, padding=1, bias=False),
                                  nn.BatchNorm2d(channels), nn.ReLU())
        self.blocks = nn.ModuleList(Block(channels, cond_dim) for _ in range(blocks))
        self.head_conv = nn.Sequential(nn.Conv2d(channels, 32, 1, bias=False),
                                       nn.BatchNorm2d(32), nn.ReLU())
        self.out = nn.Linear(32 * 64 + cond_dim, VOCAB)

    def forward(self, pieces, castle, ep, my_elo, opp_elo) -> torch.Tensor:
        cond = self.cond(rating_features(my_elo, opp_elo))
        x = self.stem(input_planes(pieces, castle, ep))
        for block in self.blocks:
            x = block(x, cond)
        flat = self.head_conv(x).flatten(1)
        return self.out(torch.cat([flat, cond], dim=1))


def parameter_count(model: nn.Module) -> int:
    return sum(p.numel() for p in model.parameters())

