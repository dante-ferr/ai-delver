use crate::environments::{GLOBAL_STATE_SIZE, LOCAL_VIEW_CELLS};
use tch::{
    nn::{self, RNN},
    Device, Kind, Tensor,
};

pub struct NetworkOutput {
    pub run_logits: Tensor,
    pub jump_logits: Tensor,
    pub values: Tensor,
}

pub struct ActorCritic {
    local: nn::Linear,
    global_norm: nn::LayerNorm,
    global: nn::Linear,
    input: nn::Sequential,
    lstm: nn::LSTM,
    output: nn::Linear,
    run_head: nn::Linear,
    jump_head: nn::Linear,
    value_head: nn::Linear,
    device: Device,
    local_feature_dim: i64,
    lstm_hidden_size: i64,
}

impl ActorCritic {
    pub fn new(
        vs: &nn::Path,
        device: Device,
        local_feature_dim: i64,
        lstm_hidden_size: i64,
        mlp_hidden_dim: i64,
    ) -> Self {
        let global_feature_dim = 64_i64;
        let fused_dim = local_feature_dim + global_feature_dim;
        let local = nn::linear(
            vs / "local",
            LOCAL_VIEW_CELLS as i64,
            local_feature_dim,
            Default::default(),
        );
        let global_norm = nn::layer_norm(
            vs / "global_norm",
            vec![GLOBAL_STATE_SIZE as i64],
            Default::default(),
        );
        let global = nn::linear(
            vs / "global",
            GLOBAL_STATE_SIZE as i64,
            global_feature_dim,
            Default::default(),
        );
        let input = nn::seq()
            .add(nn::linear(
                vs / "input_1",
                fused_dim,
                mlp_hidden_dim,
                Default::default(),
            ))
            .add_fn(Tensor::relu)
            .add(nn::linear(
                vs / "input_2",
                mlp_hidden_dim,
                lstm_hidden_size,
                Default::default(),
            ))
            .add_fn(Tensor::relu);
        let lstm = nn::lstm(
            vs / "lstm",
            lstm_hidden_size,
            lstm_hidden_size,
            Default::default(),
        );
        let output = nn::linear(vs / "output", lstm_hidden_size, 64, Default::default());
        let run_head = nn::linear(vs / "run", 64, 3, Default::default());
        let jump_head = nn::linear(vs / "jump", 64, 2, Default::default());
        let value_head = nn::linear(vs / "value", 64, 1, Default::default());
        Self {
            local,
            global_norm,
            global,
            input,
            lstm,
            output,
            run_head,
            jump_head,
            value_head,
            device,
            local_feature_dim,
            lstm_hidden_size,
        }
    }

    pub fn forward_sequence(
        &self,
        local: &Tensor,
        global: &Tensor,
        episode_starts: &Tensor,
    ) -> NetworkOutput {
        let sizes = local.size();
        let (batch, steps) = (sizes[0], sizes[1]);
        let local_features = local
            .view([-1, LOCAL_VIEW_CELLS as i64])
            .apply(&self.local)
            .relu()
            .view([batch, steps, self.local_feature_dim]);
        let global_features = global
            .view([-1, GLOBAL_STATE_SIZE as i64])
            .apply(&self.global_norm)
            .apply(&self.global)
            .relu()
            .view([batch, steps, 64]);
        let features = Tensor::cat(&[local_features, global_features], -1).apply(&self.input);
        let hidden = self
            .unroll(&features, episode_starts)
            .view([-1, self.lstm_hidden_size])
            .apply(&self.output)
            .relu();
        NetworkOutput {
            run_logits: hidden.apply(&self.run_head).view([batch, steps, 3]),
            jump_logits: hidden.apply(&self.jump_head).view([batch, steps, 2]),
            values: hidden.apply(&self.value_head).view([batch, steps]),
        }
    }

    /// Runs the LSTM over `[batch, steps, features]`, clearing the state of any
    /// sequence whose episode restarts.
    ///
    /// Stretches without a restart go through in a single call: one call per step
    /// spends nearly all of the update launching tiny GPU jobs.
    fn unroll(&self, features: &Tensor, episode_starts: &Tensor) -> Tensor {
        let (batch, steps) = (features.size()[0], features.size()[1]);
        // One device read per minibatch: which steps restart any sequence.
        let restarts = Vec::<f32>::try_from(&episode_starts.amax([0], false).to_device(Device::Cpu))
            .expect("episode starts are floats");
        let mut boundaries = vec![0];
        boundaries.extend((1..steps).filter(|&step| restarts[step as usize] != 0.0));
        boundaries.push(steps);

        let mut state = self.lstm.zero_state(batch);
        let mut outputs = Vec::with_capacity(boundaries.len() - 1);
        for segment in boundaries.windows(2) {
            let (start, end) = (segment[0], segment[1]);
            let keep = (Tensor::ones([batch], (Kind::Float, self.device))
                - episode_starts.select(1, start))
            .view([1, batch, 1]);
            state = nn::LSTMState((state.h() * &keep, state.c() * keep));
            let (output, next_state) = self
                .lstm
                .seq_init(&features.narrow(1, start, end - start), &state);
            state = next_state;
            outputs.push(output);
        }
        Tensor::cat(&outputs, 1)
    }

    pub fn initial_state(&self, batch: i64) -> nn::LSTMState {
        self.lstm.zero_state(batch)
    }

    pub fn action_and_value(
        &self,
        local: &Tensor,
        global: &Tensor,
        episode_starts: &Tensor,
        state: &mut nn::LSTMState,
    ) -> (Tensor, Tensor, Tensor, Tensor) {
        let batch = local.size()[0];
        let local_features = local.apply(&self.local).relu();
        let global_features = global.apply(&self.global_norm).apply(&self.global).relu();
        let features = Tensor::cat(&[local_features, global_features], -1).apply(&self.input);
        let keep = (Tensor::ones([batch], (Kind::Float, self.device)) - episode_starts)
            .view([1, batch, 1]);
        *state = nn::LSTMState((state.h() * &keep, state.c() * keep));
        let (hidden, next_state) = self.lstm.seq_init(&features.unsqueeze(1), state);
        *state = nn::LSTMState((next_state.h().detach(), next_state.c().detach()));
        let hidden = hidden.squeeze_dim(1).apply(&self.output).relu();
        let run_logits = hidden.apply(&self.run_head);
        let jump_logits = hidden.apply(&self.jump_head);
        let value = hidden.apply(&self.value_head).squeeze_dim(1);
        let run = run_logits.softmax(-1, Kind::Float).multinomial(1, true);
        let jump = jump_logits.softmax(-1, Kind::Float).multinomial(1, true);
        let log_prob = run_logits
            .log_softmax(-1, Kind::Float)
            .gather(1, &run, false)
            + jump_logits
                .log_softmax(-1, Kind::Float)
                .gather(1, &jump, false);
        (
            run.squeeze_dim(1),
            jump.squeeze_dim(1),
            log_prob.squeeze_dim(1),
            value,
        )
    }

    /// Deterministic greedy actions along with action confidence for showcase metrics.
    pub fn greedy_action_with_confidence(
        &self,
        local: &Tensor,
        global: &Tensor,
        episode_starts: &Tensor,
        state: &mut nn::LSTMState,
    ) -> (Tensor, Tensor, f32) {
        let batch = local.size()[0];
        let local_features = local.apply(&self.local).relu();
        let global_features = global.apply(&self.global_norm).apply(&self.global).relu();
        let features = Tensor::cat(&[local_features, global_features], -1).apply(&self.input);
        let keep = (Tensor::ones([batch], (Kind::Float, self.device)) - episode_starts)
            .view([1, batch, 1]);
        *state = nn::LSTMState((state.h() * &keep, state.c() * keep));
        let (hidden, next_state) = self.lstm.seq_init(&features.unsqueeze(1), state);
        *state = nn::LSTMState((next_state.h().detach(), next_state.c().detach()));
        let hidden = hidden.squeeze_dim(1).apply(&self.output).relu();
        let run_logits = hidden.apply(&self.run_head);
        let jump_logits = hidden.apply(&self.jump_head);
        let run_probs = run_logits.softmax(-1, Kind::Float);
        let jump_probs = jump_logits.softmax(-1, Kind::Float);
        let run = run_probs.argmax(-1, false);
        let jump = jump_probs.argmax(-1, false);
        let max_run_p =
            Vec::<f32>::try_from(&run_probs.max_dim(-1, false).0.to_device(Device::Cpu))
                .expect("run max")[0];
        let max_jump_p =
            Vec::<f32>::try_from(&jump_probs.max_dim(-1, false).0.to_device(Device::Cpu))
                .expect("jump max")[0];
        let confidence = (max_run_p + max_jump_p) / 2.0;
        (run, jump, confidence)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// The straightforward unroll: one LSTM call per step.
    fn unroll_stepwise(model: &ActorCritic, features: &Tensor, starts: &Tensor) -> Tensor {
        let batch = features.size()[0];
        let mut state = model.lstm.zero_state(batch);
        let outputs: Vec<_> = (0..features.size()[1])
            .map(|step| {
                let keep: Tensor = 1.0 - starts.select(1, step);
                let keep = keep.view([1, batch, 1]);
                state = nn::LSTMState((state.h() * &keep, state.c() * keep));
                let (output, next) = model.lstm.seq_init(&features.narrow(1, step, 1), &state);
                state = next;
                output
            })
            .collect();
        Tensor::cat(&outputs, 1)
    }

    #[test]
    fn segmented_unroll_matches_stepwise() {
        tch::manual_seed(7);
        crate::cuda_preload::ensure_torch_cuda_loaded();
        for device in [Device::Cpu, Device::cuda_if_available()] {
            let vs = nn::VarStore::new(device);
            let model = ActorCritic::new(&vs.root(), device, 16, 8, 16);
            let features = Tensor::randn([4, 12, 8], (Kind::Float, device));
            // No restarts, scattered restarts (first and last step), all restarts.
            let scattered = Tensor::zeros([4, 12], (Kind::Float, device));
            for (env, step) in [(0, 0), (1, 5), (2, 5), (3, 6), (0, 11)] {
                let _ = scattered.get(env).get(step).fill_(1.0);
            }
            for starts in [
                Tensor::zeros([4, 12], (Kind::Float, device)),
                scattered,
                Tensor::ones([4, 12], (Kind::Float, device)),
            ] {
                let difference = (model.unroll(&features, &starts)
                    - unroll_stepwise(&model, &features, &starts))
                .abs()
                .max()
                .double_value(&[]);
                assert!(difference < 1e-5, "{device:?}: {difference}");
            }
        }
    }
}
