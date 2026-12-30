//! Trains a Tacktixs network with `bullet`: (768 -> HIDDEN)x2 -> 1, optionally with output
//! buckets chosen by piece count.
//!
//! Usage: tacktixs-trainer <data.bullet[,more.bullet...]> <output_dir> <net_id>
//!                         [superbatches=30] [hidden=256] [wdl=0.0] [buckets=1] [screlu|crelu]
//!
//! `wdl` is the weight of the game result in the training target (0 = score only, as the
//! evaluation-only Lichess data needs; self-play data carries real results). `buckets` is 1 (a
//! single output neuron) or 8 (bullet's `MaterialCount<8>`, the same piece-count rule the engine
//! applies in `crates/engine/src/nnue.rs`).
//!
//! The architecture, feature order and quantisation (QA = 255, QB = 64, eval scale 400)
//! match the engine; `tools/trainer/convert_net.py` wraps the quantised output in the
//! engine's file header.

use bullet::{
    game::{inputs::Chess768, outputs::MaterialCount},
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
const BUCKETS: usize = 8;

struct Config {
    data_paths: Vec<String>,
    output_dir: String,
    net_id: String,
    superbatches: usize,
    hidden: usize,
    wdl_weight: f32,
    bucketed: bool,
    screlu: bool,
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() < 4 {
        eprintln!(
            "usage: {} <data.bullet[,more.bullet]> <output_dir> <net_id> [superbatches] [hidden] [wdl] [buckets: 1|8] [screlu|crelu]",
            args[0]
        );
        std::process::exit(2);
    }
    let buckets: usize = args.get(7).and_then(|s| s.parse().ok()).unwrap_or(1);
    if buckets != 1 && buckets != BUCKETS {
        eprintln!("buckets must be 1 or {BUCKETS}");
        std::process::exit(2);
    }
    let screlu = match args.get(8).map(String::as_str) {
        None | Some("screlu") => true,
        Some("crelu") => false,
        Some(other) => {
            eprintln!("activation must be screlu or crelu, got {other}");
            std::process::exit(2);
        }
    };
    let config = Config {
        data_paths: args[1].split(',').map(str::to_owned).collect(),
        output_dir: args[2].clone(),
        net_id: args[3].clone(),
        superbatches: args.get(4).and_then(|s| s.parse().ok()).unwrap_or(30),
        hidden: args.get(5).and_then(|s| s.parse().ok()).unwrap_or(256),
        wdl_weight: args.get(6).and_then(|s| s.parse().ok()).unwrap_or(0.0),
        bucketed: buckets == BUCKETS,
        screlu,
    };
    if config.bucketed {
        train_bucketed(&config);
    } else {
        train_plain(&config);
    }
}

fn schedule(config: &Config) -> TrainingSchedule<lr::StepLR, wdl::ConstantWDL> {
    TrainingSchedule {
        net_id: config.net_id.clone(),
        eval_scale: SCALE as f32,
        steps: TrainingSteps {
            batch_size: 16_384,
            batches_per_superbatch: 1_000,
            start_superbatch: 1,
            end_superbatch: config.superbatches,
        },
        wdl_scheduler: wdl::ConstantWDL { value: config.wdl_weight },
        lr_scheduler: lr::StepLR {
            start: 0.001,
            gamma: 0.1,
            step: (config.superbatches * 2 / 5).max(1),
        },
        save_rate: 10,
    }
}

/// Runs a built trainer. A macro because the builder's concrete type differs per bucket count.
macro_rules! run_trainer {
    ($trainer:expr, $config:expr) => {{
        let settings = LocalSettings {
            threads: 4,
            test_set: None,
            output_directory: &$config.output_dir,
            batch_queue_size: 64,
        };
        let paths: Vec<&str> = $config.data_paths.iter().map(String::as_str).collect();
        let data_loader = loader::DirectSequentialDataLoader::new(&paths);
        $trainer.run(&schedule($config), &settings, &data_loader);
    }};
}
fn train_plain(config: &Config) {
    let hidden = config.hidden;
    let screlu = config.screlu;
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
            let (stm_hidden, ntm_hidden) = if screlu {
                (l0.forward(stm_inputs).screlu(), l0.forward(ntm_inputs).screlu())
            } else {
                (l0.forward(stm_inputs).crelu(), l0.forward(ntm_inputs).crelu())
            };
            l1.forward(stm_hidden.concat(ntm_hidden))
        });
    run_trainer!(trainer, config);
}

fn train_bucketed(config: &Config) {
    let hidden = config.hidden;
    let screlu = config.screlu;
    let mut trainer = ValueTrainerBuilder::default()
        .dual_perspective()
        .optimiser(AdamW)
        .inputs(Chess768)
        .output_buckets(MaterialCount::<BUCKETS>)
        .save_format(&[
            SavedFormat::id("l0w").round().quantise::<i16>(QA),
            SavedFormat::id("l0b").round().quantise::<i16>(QA),
            // Bucket-major, so each bucket's weights are contiguous for inference.
            SavedFormat::id("l1w").round().quantise::<i16>(QB).transpose(),
            SavedFormat::id("l1b").round().quantise::<i16>(QA * QB),
        ])
        .loss_fn(|output, target| output.sigmoid().squared_error(target))
        .build(|builder, stm_inputs, ntm_inputs, output_buckets| {
            let l0 = builder.new_affine("l0", 768, hidden);
            let l1 = builder.new_affine("l1", 2 * hidden, BUCKETS);
            let (stm_hidden, ntm_hidden) = if screlu {
                (l0.forward(stm_inputs).screlu(), l0.forward(ntm_inputs).screlu())
            } else {
                (l0.forward(stm_inputs).crelu(), l0.forward(ntm_inputs).crelu())
            };
            l1.forward(stm_hidden.concat(ntm_hidden)).select(output_buckets)
        });
    run_trainer!(trainer, config);
}

