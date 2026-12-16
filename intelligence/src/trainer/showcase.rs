use crate::{
    agent::ppo::{Ppo, RehearsalTrajectory},
    config::Config,
    environments::{
        level_env::{DelverPose, LevelEnvironment, Observation},
        GLOBAL_STATE_SIZE, LOCAL_VIEW_CELLS,
    },
};
use ai_delver_level::Level;
use anyhow::{Context, Result};
use rayon::prelude::*;
use serde_json::{json, Value};
use std::sync::Arc;
use tch::{no_grad, Device, Kind, Tensor};

/// How actions are selected during an evaluation / scout episode.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum ActionMode {
    /// Deterministic argmax (GUI showcase / play).
    Greedy,
    /// Stochastic multinomial (Goal Rehearsal Lock scouts).
    Stochastic,
}

/// Result of one episode (trajectory JSON + lock metadata).
#[derive(Clone)]
pub struct ShowcaseResult {
    pub trajectory_json: String,
    pub victorious: bool,
    pub jump_takeoffs: usize,
    pub policy_confidence: f32,
    pub transitions: RehearsalTrajectory,
}

/// Runs one greedy episode (GUI showcase / play eval).
pub fn run_showcase(
    level: Arc<Level>,
    level_hash: &str,
    config: &Config,
    ppo: &Ppo,
    device: Device,
) -> Result<ShowcaseResult> {
    run_episodes(level, level_hash, config, ppo, device, &[ActionMode::Greedy])?
        .pop()
        .context("one mode produces one episode")
}

/// Runs one episode per entry of `modes`, side by side: each step is a single
/// batched policy call, then the environments advance in parallel. Results keep
/// the order of `modes`.
pub fn run_episodes(
    level: Arc<Level>,
    level_hash: &str,
    config: &Config,
    ppo: &Ppo,
    device: Device,
    modes: &[ActionMode],
) -> Result<Vec<ShowcaseResult>> {
    let config = Arc::new(config.clone());
    let mut episodes: Vec<_> = modes
        .iter()
        .map(|&mode| Episode::new(Arc::clone(&level), Arc::clone(&config), mode))
        .collect();
    let batch = episodes.len() as i64;
    let mut recurrent = ppo.model.initial_state(batch);
    let samples = modes.contains(&ActionMode::Stochastic);
    let max_steps = (config.max_seconds_per_episode * config.actions_per_second).max(1);

    for step in 0..max_steps {
        if episodes.iter().all(|episode| episode.done) {
            break;
        }
        // Finished episodes keep their row in the batch, so the LSTM state stays
        // aligned; their actions are ignored.
        let local: Vec<f32> = episodes
            .iter()
            .flat_map(|episode| episode.observation.local_view)
            .collect();
        let global: Vec<f32> = episodes
            .iter()
            .flat_map(|episode| episode.observation.global_state)
            .collect();
        let episode_start = if step == 0 { 1.0_f32 } else { 0.0 };
        let probs = no_grad(|| {
            let (run, jump) = ppo.model.action_probs(
                &Tensor::from_slice(&local)
                    .view([batch, LOCAL_VIEW_CELLS as i64])
                    .to_device(device),
                &Tensor::from_slice(&global)
                    .view([batch, GLOBAL_STATE_SIZE as i64])
                    .to_device(device),
                &Tensor::from_slice(&vec![episode_start; modes.len()]).to_device(device),
                &mut recurrent,
            );
            // One transfer for both heads.
            Tensor::cat(&[run, jump], 1).to_device(Device::Cpu)
        });
        let run_probs = probs.narrow(1, 0, 3);
        let jump_probs = probs.narrow(1, 3, 2);
        let choose = |head: &Tensor| {
            let greedy = to_indices(&head.argmax(-1, false));
            let sampled = if samples {
                to_indices(&head.multinomial(1, true).squeeze_dim(1))
            } else {
                Vec::new()
            };
            (greedy, sampled)
        };
        let (greedy_runs, sampled_runs) = choose(&run_probs);
        let (greedy_jumps, sampled_jumps) = choose(&jump_probs);
        let max_run = to_floats(&run_probs.max_dim(-1, false).0);
        let max_jump = to_floats(&jump_probs.max_dim(-1, false).0);

        episodes
            .par_iter_mut()
            .enumerate()
            .filter(|(_, episode)| !episode.done)
            .for_each(|(row, episode)| {
                let (run, jump, confidence) = match episode.mode {
                    ActionMode::Greedy => (
                        greedy_runs[row],
                        greedy_jumps[row],
                        (max_run[row] + max_jump[row]) / 2.0,
                    ),
                    // Scouts use greedy confidence only as a weak tie-break signal; sample
                    // confidence is not comparable, so leave near zero unless later needed.
                    ActionMode::Stochastic => (sampled_runs[row], sampled_jumps[row], 0.0),
                };
                episode.advance(run, jump, confidence, episode_start);
            });
    }

    episodes
        .into_iter()
        .map(|episode| episode.finish(level_hash, config.actions_per_second))
        .collect()
}

fn to_indices(tensor: &Tensor) -> Vec<i64> {
    Vec::<i64>::try_from(&tensor.to_kind(Kind::Int64)).expect("action indices")
}

fn to_floats(tensor: &Tensor) -> Vec<f32> {
    Vec::<f32>::try_from(&tensor.to_kind(Kind::Float)).expect("probabilities")
}

/// Bookkeeping for one of the episodes played side by side.
struct Episode {
    mode: ActionMode,
    env: LevelEnvironment,
    observation: Observation,
    done: bool,
    victorious: bool,
    total_reward: f32,
    total_confidence: f32,
    jump_takeoffs: usize,
    actions: Vec<Value>,
    frame_snapshots: Vec<Value>,
    prev_on_ground: bool,
    previous_on_air_vy: f32,
    transitions: RehearsalTrajectory,
}

impl Episode {
    fn new(level: Arc<Level>, config: Arc<Config>, mode: ActionMode) -> Self {
        let mut env = LevelEnvironment::new(level, config);
        env.set_augmentations_enabled(false);
        let observation = env.reset();
        let mut previous_on_air_vy = 0.0_f32;
        let first_frame = frame_snapshot_from_pose(env.delver_pose(), true, &mut previous_on_air_vy);
        let prev_on_ground = env.delver_pose().is_on_ground;
        Self {
            mode,
            env,
            observation,
            done: false,
            victorious: false,
            total_reward: 0.0,
            total_confidence: 0.0,
            jump_takeoffs: 0,
            actions: Vec::new(),
            frame_snapshots: vec![first_frame],
            prev_on_ground,
            previous_on_air_vy,
            transitions: RehearsalTrajectory {
                local: Vec::new(),
                global: Vec::new(),
                episode_starts: Vec::new(),
                runs: Vec::new(),
                jumps: Vec::new(),
                steps: 0,
            },
        }
    }

    fn advance(&mut self, run: i64, jump: i64, confidence: f32, episode_start: f32) {
        let transitions = &mut self.transitions;
        transitions
            .local
            .extend_from_slice(&self.observation.local_view);
        transitions
            .global
            .extend_from_slice(&self.observation.global_state);
        transitions.episode_starts.push(episode_start);
        transitions.runs.push(run);
        transitions.jumps.push(jump);
        transitions.steps += 1;
        self.total_confidence += confidence;
        self.actions.push(json!({
            "run": run - 1,
            "jump": jump != 0,
        }));

        let step = self.env.step(run, jump);
        if step.jump_takeoff {
            self.jump_takeoffs += 1;
        }
        self.total_reward += step.reward;
        let pose = self.env.delver_pose();
        self.frame_snapshots.push(frame_snapshot_from_pose(
            pose,
            self.prev_on_ground,
            &mut self.previous_on_air_vy,
        ));
        self.prev_on_ground = pose.is_on_ground;
        self.observation = step.observation;
        if step.done {
            self.done = true;
            self.victorious = step.victory;
        }
    }

    fn finish(self, level_hash: &str, actions_per_second: usize) -> Result<ShowcaseResult> {
        let avg_confidence = if self.transitions.steps > 0 {
            self.total_confidence / self.transitions.steps as f32
        } else {
            0.0
        };
        let trajectory = json!({
            "actions_per_second": actions_per_second,
            "victorious": self.victorious,
            "level_hash": level_hash,
            "total_reward": self.total_reward,
            "policy_confidence": avg_confidence,
            "jump_takeoffs": self.jump_takeoffs,
            "delver_actions": self.actions,
            "frame_snapshots": self.frame_snapshots,
        });
        Ok(ShowcaseResult {
            trajectory_json: serde_json::to_string(&trajectory)?,
            victorious: self.victorious,
            jump_takeoffs: self.jump_takeoffs,
            policy_confidence: avg_confidence,
            transitions: self.transitions,
        })
    }
}

fn frame_snapshot_from_pose(
    pose: DelverPose,
    prev_on_ground: bool,
    previous_on_air_vy: &mut f32,
) -> Value {
    let (locomotion_state, move_angle, is_moving_intentionally) =
        locomotion_from_pose(pose, prev_on_ground, previous_on_air_vy);
    json!({
        "entities": [{
            "entity_id": "delver",
            "entity_type": "SkeletalEntity",
            "position": [pose.x, pose.y],
            "velocity": [pose.vx, pose.vy],
            "angle": 0.0,
            "angular_velocity": 0.0,
            "state": "NORMAL",
            "locomotion_state": locomotion_state,
            "move_angle": move_angle,
            "is_moving_intentionally": is_moving_intentionally,
        }]
    })
}

/// Matches `SkeletalEntity.LAND_ANIMATION_REQUIRED_FALLING_SPEED`.
const LAND_ANIMATION_REQUIRED_FALLING_SPEED: f32 = -250.0;

fn locomotion_from_pose(
    pose: DelverPose,
    prev_on_ground: bool,
    previous_on_air_vy: &mut f32,
) -> (&'static str, Option<f64>, bool) {
    // Match Delver / SkeletalEntity: rising → JUMP, falling → FALL, hard contact → LAND.
    if !pose.is_on_ground {
        if pose.vy.abs() > 1.0 {
            *previous_on_air_vy = pose.vy;
        }
        if pose.vy > 0.0 {
            return ("JUMP", None, false);
        }
        return ("FALL", None, false);
    }

    if !prev_on_ground {
        let hard_landing = *previous_on_air_vy <= LAND_ANIMATION_REQUIRED_FALLING_SPEED;
        *previous_on_air_vy = 0.0;
        if hard_landing {
            return ("LAND", None, false);
        }
    }

    if pose.action_jump {
        return ("JUMP", None, false);
    }
    if pose.action_run.abs() > 0.1 {
        let angle = if pose.action_run < 0.0 { 180.0 } else { 0.0 };
        return ("RUN", Some(angle), true);
    }
    ("IDLE", None, false)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn pose(
        is_on_ground: bool,
        vy: f32,
        action_run: f32,
        action_jump: bool,
    ) -> DelverPose {
        DelverPose {
            x: 0.0,
            y: 0.0,
            vx: 0.0,
            vy,
            is_on_ground,
            action_run,
            action_jump,
        }
    }

    #[test]
    fn side_by_side_episodes_match_solo_ones() {
        tch::manual_seed(7);
        let level = Arc::new(
            Level::from_json(
                r#"{
                  "_name": "t",
                  "map": {
                    "grid_size": [8, 8],
                    "tile_size": [16.0, 16.0],
                    "tilemap": { "layers": [{ "elements": [
                      {"name": "Terrain", "position": [0, 0], "size": [8, 1]}
                    ]}] },
                    "world_objects_map": { "layers": [{ "elements": [
                      {"name": "delver", "position": [1, 5], "size": [1, 3]},
                      {"name": "goal", "position": [6, 5], "size": [1, 1]}
                    ]}] }
                  }
                }"#,
            )
            .expect("test level"),
        );
        let config = Config {
            max_seconds_per_episode: 4,
            ..Config::default()
        };
        let ppo = Ppo::new(config.clone(), Device::Cpu).expect("ppo");
        let play = |modes: &[ActionMode]| {
            run_episodes(Arc::clone(&level), "h", &config, &ppo, Device::Cpu, modes)
                .expect("episodes")
        };
        let solo = play(&[ActionMode::Greedy]).remove(0);
        let modes = [
            ActionMode::Stochastic,
            ActionMode::Greedy,
            ActionMode::Stochastic,
            ActionMode::Stochastic,
        ];
        let together = play(&modes);

        assert_eq!(together.len(), modes.len());
        assert_eq!(together[1].transitions.runs, solo.transitions.runs);
        assert_eq!(together[1].transitions.jumps, solo.transitions.jumps);
        assert_eq!(together[1].transitions.local, solo.transitions.local);
        assert_eq!(together[1].victorious, solo.victorious);
        assert!((together[1].policy_confidence - solo.policy_confidence).abs() < 1e-5);
        // Every episode's record must replay to itself in a fresh environment.
        for result in &together {
            let steps = result.transitions.steps;
            assert_eq!(result.transitions.runs.len(), steps);
            assert_eq!(result.transitions.episode_starts.iter().sum::<f32>(), 1.0);
            let mut env = LevelEnvironment::new(Arc::clone(&level), Arc::new(config.clone()));
            env.set_augmentations_enabled(false);
            let mut observation = env.reset();
            for index in 0..steps {
                let recorded = &result.transitions.local[index * LOCAL_VIEW_CELLS..];
                assert_eq!(&recorded[..LOCAL_VIEW_CELLS], &observation.local_view[..]);
                let step = env.step(result.transitions.runs[index], result.transitions.jumps[index]);
                assert_eq!(step.done && step.victory, index + 1 == steps && result.victorious);
                observation = step.observation;
            }
        }
    }

    #[test]
    fn locomotion_rising_is_jump_falling_is_fall() {
        let mut air_vy = 0.0;
        let (rising, _, _) =
            locomotion_from_pose(pose(false, 400.0, 0.0, false), true, &mut air_vy);
        let (falling, _, _) =
            locomotion_from_pose(pose(false, -200.0, 0.0, false), true, &mut air_vy);
        assert_eq!(rising, "JUMP");
        assert_eq!(falling, "FALL");
        assert_eq!(air_vy, -200.0);
    }

    #[test]
    fn locomotion_hard_landing_is_land() {
        let mut air_vy = 0.0;
        locomotion_from_pose(pose(false, -300.0, 0.0, false), true, &mut air_vy);
        let (landed, _, _) =
            locomotion_from_pose(pose(true, 0.0, 0.0, false), false, &mut air_vy);
        assert_eq!(landed, "LAND");
        assert_eq!(air_vy, 0.0);
    }

    #[test]
    fn locomotion_soft_landing_skips_land() {
        let mut air_vy = 0.0;
        locomotion_from_pose(pose(false, -100.0, 0.0, false), true, &mut air_vy);
        let (landed, _, _) =
            locomotion_from_pose(pose(true, 0.0, 1.0, false), false, &mut air_vy);
        assert_eq!(landed, "RUN");
    }

    #[test]
    fn locomotion_grounded_jump_action_is_jump() {
        let mut air_vy = 0.0;
        let (state, _, _) =
            locomotion_from_pose(pose(true, 0.0, 0.0, true), true, &mut air_vy);
        assert_eq!(state, "JUMP");
    }

    #[test]
    fn locomotion_grounded_run_and_idle() {
        let mut air_vy = 0.0;
        let (run, angle, moving) =
            locomotion_from_pose(pose(true, 0.0, 1.0, false), true, &mut air_vy);
        assert_eq!(run, "RUN");
        assert_eq!(angle, Some(0.0));
        assert!(moving);

        let (idle, _, _) =
            locomotion_from_pose(pose(true, 0.0, 0.0, false), true, &mut air_vy);
        assert_eq!(idle, "IDLE");
    }
}
