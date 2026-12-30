//! Trains a Tacktixs network with `bullet`: (768 -> HIDDEN)x2 -> 1 with SCReLU.
//!
//! Usage: tacktixs-trainer <data.bullet[,more.bullet...]> <output_dir> <net_id>
//!                         [superbatches=30] [hidden=256] [wdl=0.0]
//!
//! `wdl` is the weight of the game result in the training target (0 = score only, as the
//! evaluation-only Lichess data needs; self-play data carries real results).
//!
//! The architecture, feature order and quantisation (QA = 255, QB = 64, eval scale 400)
//! match `crates/engine/src/nnue.rs`; `tools/trainer/convert_net.py` wraps the quantised
//! output in the engine's file header.

use bullet::{
    game::inputs::Chess768,
    nn::optimiser::AdamW,
    trainer::{
        save::SavedFormat,
        schedule::{TrainingSchedule, TrainingSteps, lr, wdl},
        settings::LocalSettings,
    },
    value::{ValueTrainerBuilder, loader},
};

const SCALE: i32 = 400;
const QA: i16 = 255;
const QB: i16 = 64;

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() < 4 {
        eprintln!("usage: {} <data.bullet[,more.bullet]> <output_dir> <net_id> [superbatches] [hidden] [wdl]", args[0]);
        std::process::exit(2);
    }
    let data_paths: Vec<&str> = args[1].split(',').collect();
    let output_dir = args[2].as_str();
    let net_id = args[3].clone();
    let superbatches: usize = args.get(4).and_then(|s| s.parse().ok()).unwrap_or(30);
    let hidden: usize = args.get(5).and_then(|s| s.parse().ok()).unwrap_or(256);
    let wdl_weight: f32 = args.get(6).and_then(|s| s.parse().ok()).unwrap_or(0.0);

    let mut trainer = ValueTrainerBuilder::default()
        .dual_perspective()
        .optimiser(AdamW)
        .inputs(Chess768)
        .save_format(&[
            SavedFormat::id("l0w").round().quantise::<i16>(QA),
            SavedFormat::id("l0b").round().quantise::<i16>(QA),
            SavedFormat::id("l1w").round().quantise::<i16>(QB),
            SavedFormat::id("l1b").round().quantise::<i16>(QA * QB),
        ])
        .loss_fn(|output, target| output.sigmoid().squared_error(target))
        .build(|builder, stm_inputs, ntm_inputs| {
            let l0 = builder.new_affine("l0", 768, hidden);
            let l1 = builder.new_affine("l1", 2 * hidden, 1);
            let stm_hidden = l0.forward(stm_inputs).screlu();
            let ntm_hidden = l0.forward(ntm_inputs).screlu();
            l1.forward(stm_hidden.concat(ntm_hidden))
        });

    let schedule = TrainingSchedule {
        net_id,
        eval_scale: SCALE as f32,
        steps: TrainingSteps {
            batch_size: 16_384,
            batches_per_superbatch: 1_000,
            start_superbatch: 1,
            end_superbatch: superbatches,
        },
        wdl_scheduler: wdl::ConstantWDL { value: wdl_weight },
        lr_scheduler: lr::StepLR { start: 0.001, gamma: 0.1, step: (superbatches * 2 / 5).max(1) },
        save_rate: 10,
    };

    let settings = LocalSettings { threads: 4, test_set: None, output_directory: output_dir, batch_queue_size: 64 };
    let data_loader = loader::DirectSequentialDataLoader::new(&data_paths);

    trainer.run(&schedule, &settings, &data_loader);
}
