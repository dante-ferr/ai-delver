use std::collections::HashMap;
use std::fmt;

#[cfg(feature = "python")]
use pyo3::prelude::*;
use rapier2d::prelude::*;

use crate::engine::grid::TileGrid;
use crate::engine::physics_world::PhysicsWorld;
use crate::engine::world_config::WorldConfig;
use crate::world_objects::delver::{BaseDelver, DelverConfig};
use crate::world_objects::goal::BaseGoal;
use crate::world_objects::physics_entity::PhysicsEntity;

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum RuntimeError {
    EntityNotFound(String),
    DelverNotFound,
}

impl fmt::Display for RuntimeError {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::EntityNotFound(id) => write!(formatter, "Entity with id {id} not found"),
            Self::DelverNotFound => formatter.write_str("Delver entity not found"),
        }
    }
}

impl std::error::Error for RuntimeError {}

pub type RuntimeResult<T> = Result<T, RuntimeError>;

#[cfg_attr(feature = "python", pyclass)]
pub struct RustPhysicsEngine {
    grid: TileGrid,
    entities: HashMap<String, PhysicsEntity>,
    goal: BaseGoal,
    world_config: WorldConfig,
    world: PhysicsWorld,
}

impl RustPhysicsEngine {
    /// Constructs a simulation from tile geometry and a world-space delver start.
    pub fn new(
        width: usize,
        height: usize,
        solid_tiles: Vec<(usize, usize)>,
        goal_tiles: Vec<(usize, usize)>,
        spike_tiles: Vec<(usize, usize)>,
        start_x: f32,
        start_y: f32,
        tile_size: f32,
    ) -> Self {
        Self::from_geometry_ref(
            width,
            height,
            &solid_tiles,
            &goal_tiles,
            &spike_tiles,
            start_x,
            start_y,
            tile_size,
        )
    }

    /// Constructs a simulation without requiring callers to clone level geometry.
    pub fn from_geometry_ref(
        width: usize,
        height: usize,
        solid_tiles: &[(usize, usize)],
        goal_tiles: &[(usize, usize)],
        spike_tiles: &[(usize, usize)],
        start_x: f32,
        start_y: f32,
        tile_size: f32,
    ) -> Self {
        Self::from_geometry_ref_with_config(
            width,
            height,
            solid_tiles,
            goal_tiles,
            spike_tiles,
            start_x,
            start_y,
            tile_size,
            DelverConfig::default(),
            WorldConfig::default(),
        )
    }

    /// Like [`from_geometry_ref`], but with explicit archetype configs.
    pub fn from_geometry_ref_with_config(
        width: usize,
        height: usize,
        solid_tiles: &[(usize, usize)],
        goal_tiles: &[(usize, usize)],
        spike_tiles: &[(usize, usize)],
        start_x: f32,
        start_y: f32,
        tile_size: f32,
        delver_config: DelverConfig,
        world_config: WorldConfig,
    ) -> Self {
        let mut grid = TileGrid::new(width, height, tile_size);
        let mut world = PhysicsWorld::new();

        // Create player body (Dynamic body with rotation locked and CCD enabled)
        let player_body = RigidBodyBuilder::dynamic()
            .translation(vector![start_x, start_y])
            .lock_rotations()
            .additional_mass(delver_config.mass)
            .ccd_enabled(true)
            .build();
        let player_body_handle = world.rigid_bodies.insert(player_body);

        let half_w = delver_config.physics_width / 2.0;
        let half_h = delver_config.physics_height / 2.0;
        let border_radius = delver_config.border_radius;
        let player_collider = ColliderBuilder::round_cuboid(
            half_w - border_radius,
            half_h - border_radius,
            border_radius,
        )
        .density(delver_config.collider_density)
        .friction(delver_config.collider_friction)
        .restitution(delver_config.collider_restitution)
        .build();
        world.colliders.insert_with_parent(
            player_collider,
            player_body_handle,
            &mut world.rigid_bodies,
        );

        // Add static colliders for solid tiles by merging contiguous segments in each row
        let half_tile = tile_size / 2.0;
        let mut rows: std::collections::HashMap<i32, Vec<i32>> = std::collections::HashMap::new();
        for &(x, y) in solid_tiles {
            if goal_tiles.contains(&(x, y)) {
                continue;
            }
            grid.set(x, y, 1);
            rows.entry(y as i32).or_default().push(x as i32);
        }

        for (y, mut xs) in rows {
            xs.sort_unstable();
            let mut i = 0;
            while i < xs.len() {
                let start_x = xs[i];
                let mut end_x = start_x;
                while i + 1 < xs.len() && xs[i + 1] == end_x + 1 {
                    end_x = xs[i + 1];
                    i += 1;
                }

                let count = (end_x - start_x + 1) as f32;
                let segment_width = count * tile_size;
                let cell_left = start_x as f32 * tile_size;
                let cell_bottom = (height as f32 - y as f32 - 1.0) * tile_size;

                let cx = cell_left + segment_width / 2.0;
                let cy = cell_bottom + half_tile;

                let tile_collider = ColliderBuilder::cuboid(segment_width / 2.0, half_tile)
                    .translation(vector![cx, cy])
                    .friction(world_config.tile_friction)
                    .restitution(world_config.tile_restitution)
                    .build();
                world.colliders.insert(tile_collider);

                i += 1;
            }
        }

        let mut goal_x = 0.0;
        let mut goal_y = 0.0;
        if !goal_tiles.is_empty() {
            let mut min_x = usize::MAX;
            let mut max_x = 0usize;
            let mut min_y = usize::MAX;
            let mut max_y = 0usize;
            for &(x, y) in goal_tiles {
                grid.set(x, y, 3);
                min_x = min_x.min(x);
                max_x = max_x.max(x);
                min_y = min_y.min(y);
                max_y = max_y.max(y);
            }
            // Sprite / BaseGoal sit at the geometric center of the full footprint
            // (physics space). Python Goal rendering adds +tile_size on Y to match
            // pytiling tile sprites.
            goal_x = (min_x as f32 + max_x as f32 + 1.0) * 0.5 * tile_size;
            goal_y = (height as f32 - (min_y as f32 + max_y as f32 + 1.0) * 0.5) * tile_size;
        }

        // Spikes are non-solid hazard cells: no colliders, only a grid marker so
        // contact checks can kill the delver. Goal cells always win over spikes.
        for &(x, y) in spike_tiles {
            if grid.get(x as i32, y as i32) == 0 {
                grid.set(x, y, 2);
            }
        }

        let mut entities = HashMap::new();
        let mut delver = BaseDelver::new("delver".to_string(), start_x, start_y, delver_config);
        delver.body_handle = player_body_handle;
        entities.insert("delver".to_string(), PhysicsEntity::Delver(delver));

        RustPhysicsEngine {
            grid,
            entities,
            goal: BaseGoal::new(goal_x, goal_y),
            world_config,
            world,
        }
    }

    /// An explicit geometry constructor for callers that prefer a descriptive name.
    pub fn from_geometry(
        width: usize,
        height: usize,
        solid_tiles: Vec<(usize, usize)>,
        goal_tiles: Vec<(usize, usize)>,
        spike_tiles: Vec<(usize, usize)>,
        start_x: f32,
        start_y: f32,
        tile_size: f32,
    ) -> Self {
        Self::new(
            width,
            height,
            solid_tiles,
            goal_tiles,
            spike_tiles,
            start_x,
            start_y,
            tile_size,
        )
    }

    /// Advances the simulation using the same fixed-size substeps as Python.
    pub fn step_native(&mut self, dt: f32) -> RuntimeResult<BaseDelver> {
        let is_delver_dead =
            matches!(self.entities.get("delver"), Some(PhysicsEntity::Delver(ref d)) if d.is_dead);

        // Death freezes the world: the corpse stays where it died. Visual
        // clients replace it with their own effects (e.g. detached parts).
        if is_delver_dead {
            return self.get_delver_native();
        }

        let sub_dt = 1.0 / self.world_config.physics_fps;
        let mut elapsed = 0.0;
        while elapsed < dt {
            let tick_dt = (dt - elapsed).min(sub_dt);
            self.tick_physics(tick_dt);
            elapsed += tick_dt;
        }

        self.get_delver_native()
    }

    pub fn set_entity_actions_native(
        &mut self,
        id: &str,
        action_run: f32,
        action_jump: bool,
    ) -> RuntimeResult<()> {
        if let Some(entity) = self.entities.get_mut(id) {
            match entity {
                PhysicsEntity::Delver(delver) => {
                    delver.action_run = action_run;
                    delver.action_jump = action_jump;
                }
            }
            Ok(())
        } else {
            Err(RuntimeError::EntityNotFound(id.to_owned()))
        }
    }

    pub fn set_delver_action(&mut self, action_run: f32, action_jump: bool) -> RuntimeResult<()> {
        self.set_entity_actions_native("delver", action_run, action_jump)
    }

    pub fn delver(&self) -> RuntimeResult<&BaseDelver> {
        if let Some(PhysicsEntity::Delver(ref delver)) = self.entities.get("delver") {
            Ok(delver)
        } else {
            Err(RuntimeError::DelverNotFound)
        }
    }

    pub fn get_delver_native(&self) -> RuntimeResult<BaseDelver> {
        self.delver().cloned()
    }

    pub fn goal(&self) -> &BaseGoal {
        &self.goal
    }

    pub fn get_goal_native(&self) -> BaseGoal {
        self.goal.clone()
    }

    pub fn goal_position(&self) -> (f32, f32) {
        (self.goal.x, self.goal.y)
    }

    pub fn max_velocity(&self) -> (f32, f32) {
        match self.entities.get("delver") {
            Some(PhysicsEntity::Delver(delver)) => (delver.config.max_vx, delver.config.max_vy),
            None => {
                let config = DelverConfig::default();
                (config.max_vx, config.max_vy)
            }
        }
    }

    pub fn get_entity_rotation_native(&self, id: &str) -> RuntimeResult<f32> {
        if let Some(entity) = self.entities.get(id) {
            let rb = &self.world.rigid_bodies[entity.body_handle()];
            Ok(rb.rotation().angle())
        } else {
            Err(RuntimeError::EntityNotFound(id.to_owned()))
        }
    }

    pub fn local_view(&self, id: &str, radius: i32) -> RuntimeResult<Vec<i32>> {
        if let Some(entity) = self.entities.get(id) {
            let (ex, ey) = match entity {
                PhysicsEntity::Delver(delver) => (delver.x, delver.y),
            };

            let tx = (ex / self.grid.tile_size).floor() as i32;
            let map_height_px = self.grid.height as f32 * self.grid.tile_size;
            let ty = ((map_height_px - ey) / self.grid.tile_size).floor() as i32;
            let mut view = Vec::new();

            for dy in -radius..=radius {
                for dx in -radius..=radius {
                    let gx = tx + dx;
                    let gy = ty + dy;
                    let tile = self.grid.get(gx, gy);
                    let cell = if gx < 0
                        || gy < 0
                        || gx >= self.grid.width as i32
                        || gy >= self.grid.height as i32
                    {
                        1
                    } else if tile == 1 {
                        1
                    } else {
                        0
                    };
                    view.push(cell);
                }
            }

            Ok(view)
        } else {
            Err(RuntimeError::EntityNotFound(id.to_owned()))
        }
    }
}

#[cfg(feature = "python")]
fn runtime_error_to_py(error: RuntimeError) -> pyo3::PyErr {
    pyo3::exceptions::PyKeyError::new_err(error.to_string())
}

#[cfg(feature = "python")]
#[pyo3::pymethods]
impl RustPhysicsEngine {
    #[new]
    #[pyo3(signature = (
        width,
        height,
        solid_tiles,
        goal_tiles,
        spike_tiles,
        start_x,
        start_y,
        tile_size,
        delver_config_path = None,
    ))]
    fn py_new(
        width: usize,
        height: usize,
        solid_tiles: Vec<(usize, usize)>,
        goal_tiles: Vec<(usize, usize)>,
        spike_tiles: Vec<(usize, usize)>,
        start_x: f32,
        start_y: f32,
        tile_size: f32,
        delver_config_path: Option<String>,
    ) -> Self {
        let delver_config = match delver_config_path.as_deref() {
            Some(path) => {
                let path = std::path::Path::new(path);
                match DelverConfig::load(path) {
                    Ok(cfg) => {
                        eprintln!(
                            "delver config: {} (hazard_offset_y={})",
                            path.display(),
                            cfg.hazard_offset_y
                        );
                        cfg
                    }
                    Err(err) => {
                        eprintln!(
                            "warning: failed to load delver config {} ({err}); using defaults",
                            path.display()
                        );
                        DelverConfig::default()
                    }
                }
            }
            None => DelverConfig::default(),
        };
        Self::from_geometry_ref_with_config(
            width,
            height,
            &solid_tiles,
            &goal_tiles,
            &spike_tiles,
            start_x,
            start_y,
            tile_size,
            delver_config,
            WorldConfig::default(),
        )
    }

    #[pyo3(name = "step")]
    fn step_py(&mut self, py: pyo3::Python<'_>, dt: f32) -> pyo3::PyResult<BaseDelver> {
        py.allow_threads(|| self.step_native(dt))
            .map_err(runtime_error_to_py)
    }

    #[pyo3(name = "set_entity_actions")]
    fn set_entity_actions_py(
        &mut self,
        id: &str,
        action_run: f32,
        action_jump: bool,
    ) -> pyo3::PyResult<()> {
        self.set_entity_actions_native(id, action_run, action_jump)
            .map_err(runtime_error_to_py)
    }

    #[pyo3(name = "get_delver")]
    fn get_delver_py(&self) -> pyo3::PyResult<BaseDelver> {
        self.get_delver_native().map_err(runtime_error_to_py)
    }

    #[pyo3(name = "get_goal")]
    fn get_goal_py(&self) -> BaseGoal {
        self.get_goal_native()
    }

    #[pyo3(name = "get_goal_position")]
    fn get_goal_position_py(&self) -> (f32, f32) {
        self.goal_position()
    }

    #[pyo3(name = "get_entity_rotation")]
    fn get_entity_rotation_py(&self, id: &str) -> pyo3::PyResult<f32> {
        self.get_entity_rotation_native(id)
            .map_err(runtime_error_to_py)
    }

    #[pyo3(name = "get_local_view")]
    fn get_local_view_py(&self, id: &str, radius: i32) -> pyo3::PyResult<Vec<i32>> {
        self.local_view(id, radius).map_err(runtime_error_to_py)
    }
}

impl RustPhysicsEngine {
    fn tick_physics(&mut self, dt: f32) {
        self.world
            .query_pipeline
            .update(&self.world.rigid_bodies, &self.world.colliders);

        // 1. Delegate pre-step updates to all dynamic entities
        let entity_ids: Vec<String> = self.entities.keys().cloned().collect();
        for id in &entity_ids {
            let entity = self.entities.get_mut(id).unwrap();
            if entity.is_dead() {
                continue;
            }
            entity.pre_step(dt, &mut self.world);
        }

        // 2. Step the Physics World simulation
        let gravity = vector![0.0, self.world_config.gravity];
        self.world.step(&gravity, dt, &self.world_config);

        // Update query pipeline after step so post-step raycasts query the new positions
        self.world
            .query_pipeline
            .update(&self.world.rigid_bodies, &self.world.colliders);

        // 3. Delegate post-step updates
        for id in &entity_ids {
            let entity = self.entities.get_mut(id).unwrap();
            if entity.is_dead() {
                continue;
            }
            entity.post_step(&mut self.world, &self.grid);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::world_objects::delver::DeathCause;

    #[test]
    fn native_api_constructs_without_python() {
        let solids = [(0, 4), (1, 4), (2, 4), (3, 4), (4, 4)];
        let goals = [(3, 3)];
        let mut engine =
            RustPhysicsEngine::from_geometry_ref(5, 5, &solids, &goals, &[], 24.0, 40.0, 16.0);

        engine.set_delver_action(1.0, false).unwrap();
        assert_eq!(engine.goal_position(), (56.0, 24.0));
        assert_eq!(engine.local_view("delver", 7).unwrap().len(), 225);
        assert_eq!(engine.local_view("delver", 12).unwrap().len(), 625);
        assert_eq!(engine.local_view("delver", 14).unwrap().len(), 841);
        assert_eq!(engine.max_velocity(), (500.0, 1000.0));
    }

    #[test]
    fn goal_sprite_uses_footprint_center() {
        // Bottom-left (2, 3), size 2x2 → cells (2,2),(3,2),(2,3),(3,3)
        let goals = [(2, 2), (3, 2), (2, 3), (3, 3)];
        let engine =
            RustPhysicsEngine::from_geometry_ref(6, 5, &[], &goals, &[], 24.0, 40.0, 16.0);
        // Footprint center: x midpoint of tiles 2..3 → 48; y midpoint → 32
        assert_eq!(engine.goal_position(), (48.0, 32.0));
    }

    #[test]
    fn spike_contact_kills_delver() {
        let tile = 16.0_f32;
        let floor_row = 5_usize;
        let solids: Vec<(usize, usize)> = (0..8).map(|x| (x, floor_row)).collect();
        // Spike at torso height (not floor surface): feet-only contact must not kill.
        // Standing COM ≈ floor_top + half_h; hazard mask is width×height at offset_y.
        let spikes = [(4, floor_row - 2)];

        let half_h = DelverConfig::default().physics_height / 2.0;
        let floor_top = 1.0 * tile;
        let start_x = 1.5 * tile;
        let start_y = floor_top + half_h + 1.0;

        let mut engine = RustPhysicsEngine::from_geometry_ref(
            8,
            6,
            &solids,
            &[],
            &spikes,
            start_x,
            start_y,
            tile,
        );

        engine.set_delver_action(1.0, false).unwrap();
        let mut died = None;
        for _ in 0..600 {
            let d = engine.step_native(1.0 / 60.0).unwrap();
            if d.is_dead {
                died = Some(d);
                break;
            }
        }

        let died = died.expect("delver must die when hazard mask hits the spike");
        assert_eq!(died.death_cause, Some(DeathCause::Hazard));

        // Death freezes the world: the corpse no longer moves.
        let mut state = engine.step_native(1.0 / 60.0).unwrap();
        let frozen = (state.x, state.y);
        for _ in 0..30 {
            state = engine.step_native(1.0 / 60.0).unwrap();
        }
        assert_eq!(
            (state.x, state.y),
            frozen,
            "dead delver must stay frozen in place"
        );
    }

    #[test]
    fn floor_spike_standing_kills_delver() {
        let tile = 16.0_f32;
        let floor_row = 5_usize;
        let solids: Vec<(usize, usize)> = (0..8).map(|x| (x, floor_row)).collect();
        let spikes = [(4, floor_row - 1)];

        let cfg = DelverConfig::default();
        let half_h = cfg.physics_height / 2.0;
        let floor_top = 1.0 * tile;
        let start_x = 4.5 * tile;
        let start_y = floor_top + half_h + 1.0;

        let mut engine = RustPhysicsEngine::from_geometry_ref(
            8,
            6,
            &solids,
            &[],
            &spikes,
            start_x,
            start_y,
            tile,
        );

        engine.set_delver_action(0.0, false).unwrap();
        let mut died = None;
        for _ in 0..180 {
            let d = engine.step_native(1.0 / 60.0).unwrap();
            if d.is_dead {
                died = Some(d);
                break;
            }
        }
        let died = died.expect("standing on floor spikes must kill (aligned torso bottom)");
        assert_eq!(died.death_cause, Some(DeathCause::Hazard));
    }

    #[test]
    fn hazard_mask_stays_within_physics_top() {
        let cfg = DelverConfig::default();
        let hazard = crate::world_objects::components::aabb_mask::AabbMask::with_offsets(
            cfg.hazard_width,
            cfg.hazard_height,
            0.0,
            cfg.hazard_offset_y,
        )
        .bounds(0.0, 0.0);
        let phys_top = cfg.physics_height / 2.0;
        assert!(
            hazard.top <= phys_top + 1e-3,
            "hazard top {} must stay at/below physics top {} (ceiling false positives)",
            hazard.top,
            phys_top
        );
        assert!(
            hazard.bottom < -3.0,
            "hazard bottom {} must reach into the floor-spike band when standing",
            hazard.bottom
        );
    }

    #[test]
    fn fall_death_freezes_world() {
        let mut engine =
            RustPhysicsEngine::from_geometry_ref(4, 4, &[], &[], &[], 24.0, 40.0, 16.0);

        let mut died = None;
        for _ in 0..600 {
            let d = engine.step_native(1.0 / 60.0).unwrap();
            if d.is_dead {
                died = Some(d);
                break;
            }
        }

        let died = died.expect("delver must fall out of the world");
        assert_eq!(died.death_cause, Some(DeathCause::Fall));

        let state = engine.step_native(1.0 / 60.0).unwrap();
        assert_eq!((state.x, state.y), (died.x, died.y));
    }

    /// Empirical jump envelope vs tile surfaces (y-up world, row 0 = top of grid).
    ///
    /// Tuned for reliable +4 surface rise (~64px) with apex ~70px (~4.4 tiles) so
    /// wall-kiss landings are not subframe-fragile. A +5 rise (80px) stays unreachable.
    #[test]
    fn measures_jump_apex_and_ledge_landing() {
        let tile = 16.0_f32;
        let width = 16_usize;
        let height = 14_usize;
        let floor_row = height - 1; // bottom row
        let half_h = DelverConfig::default().physics_height / 2.0;
        let half_w = DelverConfig::default().physics_width / 2.0;

        // Continuous floor on the bottom row.
        let mut solids: Vec<(usize, usize)> = (0..width).map(|x| (x, floor_row)).collect();
        // Floating +4 ledge (row delta 4) — wide enough to stand on after a wall-kiss.
        let ledge4 = floor_row - 4;
        for x in 6..10 {
            solids.push((x, ledge4));
        }
        // Floating +5 ledge further right (should remain unreachable).
        let ledge5 = floor_row - 5;
        for x in 12..15 {
            solids.push((x, ledge5));
        }

        let floor_top = (height - floor_row) as f32 * tile; // == tile
        let ledge4_top = (height - ledge4) as f32 * tile;
        let ledge5_top = (height - ledge5) as f32 * tile;
        // Start kissing the left face of the +4 ledge (wall-kiss takeoff).
        let ledge4_left = 6.0 * tile;
        let start_x = ledge4_left - half_w - 0.5;
        let start_y = floor_top + half_h + 1.0;

        let mut engine = RustPhysicsEngine::from_geometry_ref(
            width,
            height,
            &solids,
            &[],
            &[],
            start_x,
            start_y,
            tile,
        );

        // Settle onto the floor.
        engine.set_delver_action(0.0, false).unwrap();
        for _ in 0..120 {
            let _ = engine.step_native(1.0 / 60.0).unwrap();
        }
        let grounded = engine.delver().unwrap();
        let stand_y = grounded.y;
        let stand_feet = stand_y - half_h;
        assert!(
            grounded.is_on_ground,
            "expected to be grounded after settle; feet={stand_feet}, floor_top={floor_top}"
        );

        // Jump while holding run into the ledge face (wall-kiss ascent).
        // Hold Jump for a fixed ascent window (full height); never re-press after.
        engine.set_delver_action(1.0, true).unwrap();
        let mut max_y = stand_y;
        let mut max_feet = stand_feet;
        let mut landed_on_4 = false;
        let mut landed_on_5 = false;
        let hold_jump_frames = 40_usize;

        for i in 0..300 {
            let d = engine.step_native(1.0 / 60.0).unwrap();
            engine
                .set_delver_action(1.0, i + 1 < hold_jump_frames)
                .unwrap();
            max_y = max_y.max(d.y);
            max_feet = max_feet.max(d.y - half_h);
            if d.is_on_ground {
                let feet = d.y - half_h;
                if d.x >= 6.0 * tile && d.x < 10.0 * tile && (feet - ledge4_top).abs() < 4.0 {
                    landed_on_4 = true;
                }
                if d.x >= 12.0 * tile && d.x < 15.0 * tile && (feet - ledge5_top).abs() < 4.0 {
                    landed_on_5 = true;
                }
            }
        }

        let rise_px = max_y - stand_y;
        let rise_tiles = rise_px / tile;
        let feet_rise_px = max_feet - stand_feet;
        eprintln!(
            "jump_measure stand_y={stand_y:.3} stand_feet={stand_feet:.3} floor_top={floor_top:.3}"
        );
        eprintln!(
            "jump_measure max_y={max_y:.3} rise_px={rise_px:.3} rise_tiles={rise_tiles:.3}"
        );
        eprintln!(
            "jump_measure max_feet={max_feet:.3} feet_rise_px={feet_rise_px:.3} feet_rise_tiles={}",
            feet_rise_px / tile
        );
        eprintln!(
            "jump_measure ledge4_top={ledge4_top:.3} ledge5_top={ledge5_top:.3} landed4={landed_on_4} landed5={landed_on_5}"
        );

        // Ballistic target ~70px / 4.375 tiles; Rapier should land in a tight band.
        // Contact with the ledge face can shave a little off free-apex, so allow a wider floor.
        assert!(
            (4.2..=4.5).contains(&rise_tiles),
            "expected ~4.2–4.5 tile COM rise, got {rise_tiles}"
        );
        assert!(
            landed_on_4,
            "must land on +4 via wall-kiss approach; feet apex was {max_feet}, ledge4_top={ledge4_top}"
        );
        assert!(
            !landed_on_5,
            "must not land on a +5 surface rise (80px); feet apex was {max_feet}"
        );
    }

    /// Early Jump release cuts upward velocity → short hop below full held apex.
    #[test]
    fn early_jump_release_shortens_apex() {
        let tile = 16.0_f32;
        let width = 12_usize;
        let height = 12_usize;
        let floor_row = height - 1;
        let half_h = DelverConfig::default().physics_height / 2.0;
        let solids: Vec<(usize, usize)> = (0..width).map(|x| (x, floor_row)).collect();
        let floor_top = (height - floor_row) as f32 * tile;
        let start_x = 4.0 * tile;
        let start_y = floor_top + half_h + 1.0;

        let measure_apex = |hold_frames: usize| -> f32 {
            let mut engine = RustPhysicsEngine::from_geometry_ref(
                width,
                height,
                &solids,
                &[],
                &[],
                start_x,
                start_y,
                tile,
            );
            engine.set_delver_action(0.0, false).unwrap();
            for _ in 0..120 {
                let _ = engine.step_native(1.0 / 60.0).unwrap();
            }
            let stand_y = engine.delver().unwrap().y;
            let mut max_y = stand_y;
            for i in 0..180 {
                let hold = i < hold_frames;
                engine.set_delver_action(0.0, hold).unwrap();
                let d = engine.step_native(1.0 / 60.0).unwrap();
                max_y = max_y.max(d.y);
            }
            max_y - stand_y
        };

        // Hold for many frames → full apex; tap for 2 frames → short hop.
        let full_rise = measure_apex(60);
        let short_rise = measure_apex(2);
        eprintln!("jump_cut full_rise={full_rise:.3} short_rise={short_rise:.3}");
        assert!(
            (67.0..=73.0).contains(&full_rise),
            "held jump should reach ~70px COM rise, got {full_rise}"
        );
        assert!(
            short_rise < full_rise * 0.75,
            "early release should cut apex well below full; short={short_rise} full={full_rise}"
        );
        assert!(
            short_rise > 15.0,
            "short hop should still leave the ground; got {short_rise}"
        );
    }

    /// A Delver resting on the last pixels of a ledge stays grounded and can jump.
    ///
    /// The inset ray pair overshoots the edge there, so only the flat-bottom edge
    /// pair can see the tile the body is still standing on.
    #[test]
    fn standing_on_a_ledge_lip_stays_grounded() {
        let tile = 16.0_f32;
        let width = 20_usize;
        let height = 12_usize;
        let floor_row = height - 1;
        let config = DelverConfig::default();
        let half_w = config.physics_width / 2.0;
        let half_h = config.physics_height / 2.0;
        let floor_top = (height - floor_row) as f32 * tile;
        // Left half solid, pit to the right of `edge_x`.
        let solids: Vec<(usize, usize)> = (0..10).map(|x| (x, floor_row)).collect();
        let edge_x = 10.0 * tile;

        // 2px of the body still overlaps the tile; both inset rays are past the edge.
        let mut engine = RustPhysicsEngine::from_geometry_ref(
            width,
            height,
            &solids,
            &[],
            &[],
            edge_x + half_w - 2.0,
            floor_top + half_h + 1.0,
            tile,
        );
        engine.set_delver_action(0.0, false).unwrap();
        let mut delver = engine.delver().unwrap().clone();
        for _ in 0..120 {
            delver = engine.step_native(1.0 / 60.0).unwrap();
        }

        assert!(
            (delver.y - half_h - floor_top).abs() < 1.0,
            "expected to rest on the ledge; feet={}, floor_top={floor_top}",
            delver.y - half_h
        );
        assert!(
            delver.is_on_ground,
            "a Delver resting on a ledge lip must read as grounded"
        );

        engine.set_delver_action(0.0, true).unwrap();
        let jumped = engine.step_native(1.0 / 60.0).unwrap();
        assert!(
            jumped.vy > 0.0,
            "must be able to jump off a ledge lip; vy={}",
            jumped.vy
        );
    }

    /// Same-height coyote gap envelope: gap of 8 empty tiles is reachable; 9 is not.
    ///
    /// Matches ``platforming_limits`` authoring budget (COM coyote travel + ray-inset
    /// overhang ≈ 8.75 tiles → floor to 8).
    #[test]
    fn measures_same_height_coyote_gap_reach() {
        let tile = 16.0_f32;
        let height = 8_usize;
        let floor_row = height - 1;
        let half_h = DelverConfig::default().physics_height / 2.0;
        let half_w = DelverConfig::default().physics_width / 2.0;
        let floor_top = (height - floor_row) as f32 * tile;
        let inward = DelverConfig::default().ray_offset_inward;
        let coyote_frames =
            (DelverConfig::default().jump_tolerance_max * 60.0).floor() as i32;

        let try_clear = |gap_tiles: usize, coyote_delay_frames: i32| -> (bool, f32) {
            let left_end = 12_usize;
            let right_start = left_end + gap_tiles;
            let width = right_start + 10;
            let mut solids: Vec<(usize, usize)> = Vec::new();
            for x in 0..left_end {
                solids.push((x, floor_row));
            }
            for x in right_start..width {
                solids.push((x, floor_row));
            }

            let start_x = 2.0 * tile + half_w;
            let start_y = floor_top + half_h + 1.0;
            let mut engine = RustPhysicsEngine::from_geometry_ref(
                width,
                height,
                &solids,
                &[],
                &[],
                start_x,
                start_y,
                tile,
            );

            engine.set_delver_action(0.0, false).unwrap();
            for _ in 0..60 {
                let _ = engine.step_native(1.0 / 60.0).unwrap();
            }

            let right_catch_x = right_start as f32 * tile - (half_w - inward);
            let mut landed_far = false;
            let mut max_x = start_x;
            let mut airborne_frames = -1_i32;
            let mut jumped = false;
            let mut holding_jump = false;
            for _ in 0..500 {
                let peek = engine.delver().unwrap();
                if peek.is_on_ground {
                    airborne_frames = -1;
                } else if airborne_frames < 0 {
                    airborne_frames = 0;
                } else {
                    airborne_frames += 1;
                }
                if !jumped && airborne_frames >= coyote_delay_frames && airborne_frames >= 0 {
                    jumped = true;
                    holding_jump = true;
                }
                engine.set_delver_action(1.0, holding_jump).unwrap();
                let d = engine.step_native(1.0 / 60.0).unwrap();
                if holding_jump && d.vy <= 0.0 {
                    holding_jump = false;
                }
                max_x = max_x.max(d.x);
                if d.is_dead {
                    break;
                }
                if d.is_on_ground && jumped {
                    let feet = d.y - half_h;
                    if d.x >= right_catch_x && (feet - floor_top).abs() < 4.0 {
                        landed_far = true;
                        break;
                    }
                    if d.x < right_catch_x {
                        break;
                    }
                }
            }
            (landed_far, max_x)
        };

        let clear_gap = |gap_tiles: usize| -> bool {
            let mut best = false;
            let mut best_x = 0.0_f32;
            // Sweep coyote delay: 0 = jump first airborne frame; late ≈ full coyote.
            for delay in 0..=coyote_frames {
                let (ok, max_x) = try_clear(gap_tiles, delay);
                if max_x > best_x {
                    best_x = max_x;
                }
                if ok {
                    best = true;
                }
            }
            eprintln!("gap={gap_tiles} cleared={best} best_max_x={best_x:.2}");
            best
        };

        assert!(
            clear_gap(8),
            "expected to clear a same-height gap of 8 empty tiles with coyote jump"
        );
        assert!(
            !clear_gap(9),
            "must not clear a same-height gap of 9 empty tiles"
        );
    }
}
