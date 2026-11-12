# Scenic generates bounded parameter variations. The project runner consumes
# the samples and implements the dynamic actors, events, and measurements.
param ego_speed_factor = Range(0.95, 1.05)
param event_delay = Range(-0.15, 0.15)
param pedestrian_speed_factor = Range(0.95, 1.05)
param vehicle_throttle_factor = Range(0.95, 1.05)
param weather_strength = Range(0.0, 1.0)
param camera_noise = Range(0.0, 8.0)
param pedestrian_x_shift = Range(-1.0, 1.0)
param lead_gap = Range(20.0, 30.0)
param oncoming_intrusion = Range(0.25, 0.50)
param worksite_zone = Range(4.0, 12.0)
param traffic_count = Range(1, 4)
param traffic_gap = Range(0.2, 1.6)

# A minimal abstract scene is required by Scenic. The CARLA scene itself is
# spawned by the existing project executor from the sampled JSON files.
ego = new Object at 0 @ 0