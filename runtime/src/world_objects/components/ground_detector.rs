use rapier2d::prelude::*;

#[derive(Clone, Default)]
pub struct GroundDetector {
    pub ray_offset_inward: f32,
    pub edge_ray_offset_inward: f32,
    pub ray_y_offset: f32,
    pub max_toi: f32,
}

impl GroundDetector {
    pub fn new(
        ray_offset_inward: f32,
        edge_ray_offset_inward: f32,
        ray_y_offset: f32,
        max_toi: f32,
    ) -> Self {
        GroundDetector {
            ray_offset_inward,
            edge_ray_offset_inward,
            ray_y_offset,
            max_toi,
        }
    }

    pub fn check_grounded(
        &self,
        player_pos: &Vector<f32>,
        width: f32,
        height: f32,
        rigid_body_set: &RigidBodySet,
        collider_set: &ColliderSet,
        query_pipeline: &QueryPipeline,
        self_handle: RigidBodyHandle,
    ) -> bool {
        let half_w = width / 2.0;
        let ray_y = player_pos.y - height / 2.0 + self.ray_y_offset;
        let ray_dir = vector![0.0, -1.0];
        let filter = QueryFilter::default().exclude_rigid_body(self_handle);

        let pair_hits = |offset: f32| {
            [player_pos.x - half_w + offset, player_pos.x + half_w - offset]
                .into_iter()
                .any(|x| {
                    query_pipeline
                        .cast_ray(
                            rigid_body_set,
                            collider_set,
                            &Ray::new(point![x, ray_y], ray_dir),
                            self.max_toi,
                            true,
                            filter,
                        )
                        .is_some()
                })
        };

        // Inset pair first: it covers ordinary standing and grants ledge overhang
        // tolerance. The edge pair only decides the lip case, where the inset rays
        // are already past the edge while the collider still rests on the tile.
        pair_hits(self.ray_offset_inward) || pair_hits(self.edge_ray_offset_inward)
    }
}
