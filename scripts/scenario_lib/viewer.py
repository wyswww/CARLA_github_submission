"""Optional real-time RGB preview of an executing scenario."""
from collections import deque
import os

import carla
import numpy as np
import pygame


class ScenarioViewer:
    def __init__(self, world, vehicle, title, weather=None, camera=None, first_person=False):
        pygame.init()
        self.screen = pygame.display.set_mode((960, 540))
        pygame.display.set_caption('CARLA scenario: ' + title + '  |  Esc: close')
        self.font = pygame.font.Font(None, 25)
        self.clock = pygame.time.Clock()
        self.first_person = bool(first_person)
        self.manual_steer = 0.0
        self.frames = deque(maxlen=64)
        self.depth_frames = deque(maxlen=64)
        self.pending_rgb = {}
        self.pending_depth = {}
        self.frames_displayed = 0
        self.fogged_frames = 0
        camera = camera or {}
        self.camera_noise = float(camera.get('noise_stddev', 0.0))
        self.camera_contrast = float(camera.get('contrast', 1.0))
        self.camera_rng = np.random.default_rng(27)
        # Native AWeigongcunWeather now renders real height fog, so the old
        # depth-image screen overlay is disabled to avoid double fog.
        self.fog_density = 0.0
        self.fog_distance = float((weather or {}).get('fog_distance', 30.0))
        self.capture_path = os.environ.get('CARLA_SCENARIO_PREVIEW_CAPTURE')
        self.capture_after_frames = int(os.environ.get(
            'CARLA_SCENARIO_PREVIEW_CAPTURE_FRAME', '20'))
        self.camera = None
        self.depth_camera = None
        try:
            blueprint = world.get_blueprint_library().find('sensor.camera.rgb')
            blueprint.set_attribute('image_size_x', '960')
            blueprint.set_attribute('image_size_y', '540')
            blueprint.set_attribute('fov', '90')
            if self.first_person:
                # Hood/bumper camera: CARLA's Lincoln mesh has no usable
                # cockpit interior, so a camera at the seat is inside opaque
                # bodywork. Put it just beyond the front bumper instead.
                transform = carla.Transform(carla.Location(x=2.8, z=1.6),
                                            carla.Rotation(pitch=-6))
            else:
                transform = carla.Transform(carla.Location(x=-6.5, z=3.2),
                                            carla.Rotation(pitch=-12))
            self.camera = world.spawn_actor(blueprint, transform, attach_to=vehicle)
            self.camera.listen(self.frames.append)
            if self.fog_density >= 20.0:
                depth = world.get_blueprint_library().find('sensor.camera.depth')
                for key, value in (('image_size_x', '960'), ('image_size_y', '540'), ('fov', '90')):
                    depth.set_attribute(key, value)
                self.depth_camera = world.spawn_actor(depth, transform, attach_to=vehicle)
                self.depth_camera.listen(self.depth_frames.append)
        except Exception:
            if self.camera:
                self.camera.stop()
                self.camera.destroy()
            pygame.quit()
            raise

    def manual_control(self):
        """Keyboard driving for the desktop manual scenario session."""
        pressed = pygame.key.get_pressed()
        forward = pressed[pygame.K_w] or pressed[pygame.K_UP]
        backward = pressed[pygame.K_s] or pressed[pygame.K_DOWN]
        left = pressed[pygame.K_a] or pressed[pygame.K_LEFT]
        right = pressed[pygame.K_d] or pressed[pygame.K_RIGHT]
        target_steer = 0.7 * (int(right) - int(left))
        self.manual_steer += (target_steer - self.manual_steer) * 0.25
        if backward:
            return carla.VehicleControl(throttle=0.0, brake=0.8,
                                        steer=self.manual_steer)
        if forward:
            return carla.VehicleControl(throttle=0.55, brake=0.0,
                                        steer=self.manual_steer)
        return carla.VehicleControl(throttle=0.0, brake=0.0,
                                    steer=self.manual_steer)

    def render(self, elapsed):
        for event in pygame.event.get():
            if event.type == pygame.QUIT or (event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE):
                return False
        frame = None
        depth_frame = None
        if self.depth_camera:
            while self.frames:
                item = self.frames.popleft()
                self.pending_rgb[item.frame] = item
            while self.depth_frames:
                item = self.depth_frames.popleft()
                self.pending_depth[item.frame] = item
            common = self.pending_rgb.keys() & self.pending_depth.keys()
            if common:
                key = max(common)
                frame, depth_frame = self.pending_rgb[key], self.pending_depth[key]
                self.pending_rgb = {k: v for k, v in self.pending_rgb.items() if k > key}
                self.pending_depth = {k: v for k, v in self.pending_depth.items() if k > key}
            # Avoid unbounded memory if either sensor stops delivering frames.
            self.pending_rgb = dict(list(self.pending_rgb.items())[-64:])
            self.pending_depth = dict(list(self.pending_depth.items())[-64:])
        elif self.frames:
            frame = self.frames.pop()
            self.frames.clear()
        if frame is not None:
            pixels = np.frombuffer(frame.raw_data, dtype=np.uint8).reshape((frame.height, frame.width, 4))
            rgb = pixels[:, :, :3][:, :, ::-1]
            if depth_frame is not None:
                raw = np.frombuffer(depth_frame.raw_data, dtype=np.uint8).reshape((frame.height, frame.width, 4)).astype(np.float32)
                distance = (raw[:, :, 2] + raw[:, :, 1] * 256.0 + raw[:, :, 0] * 65536.0) * (1000.0 / 16777215.0)
                start = max(2.0, self.fog_distance * 0.25)
                decay = max(8.0, self.fog_distance * 0.8)
                alpha = (1.0 - np.exp(-np.maximum(distance - start, 0.0) / decay)) * min(1.0, self.fog_density / 100.0)
                rgb = (rgb.astype(np.float32) * (1.0 - alpha[:, :, None]) +
                       np.array([190.0, 195.0, 199.0]) * alpha[:, :, None]).clip(0, 255).astype(np.uint8)
                self.fogged_frames += 1
            if self.camera_noise > 0.0:
                noise = self.camera_rng.normal(0.0, self.camera_noise,
                                               (frame.height, frame.width, 1))
                rgb = np.clip(rgb.astype(np.float32) + noise, 0, 255).astype(np.uint8)
            if abs(self.camera_contrast - 1.0) > 1e-3:
                rgb = np.clip((rgb.astype(np.float32) - 127.5) * self.camera_contrast + 127.5,
                              0, 255).astype(np.uint8)
            surface = pygame.surfarray.make_surface(rgb.swapaxes(0, 1))
            self.screen.blit(surface, (0, 0))
            self.frames_displayed += 1
            if self.capture_path and self.frames_displayed >= self.capture_after_frames:
                pygame.image.save(surface, self.capture_path)
                self.capture_path = None
        label = self.font.render(f'Simulation: {elapsed:.1f} s     Esc: close', True, (255, 255, 255), (0, 0, 0))
        self.screen.blit(label, (10, 10))
        pygame.display.flip()
        self.clock.tick(20)
        return True

    def close(self):
        if self.depth_camera:
            self.depth_camera.stop()
            self.depth_camera.destroy()
            self.depth_camera = None
        if self.camera:
            self.camera.stop()
            self.camera.destroy()
            self.camera = None
        pygame.quit()
