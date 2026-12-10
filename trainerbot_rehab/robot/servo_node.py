#!/usr/bin/env python3
"""Smooth 50 Hz camera-tilt servo driver for TurtleBot3 Raspberry Pi.

Supports both Dynamixel servos (Protocol 2.0 via dynamixel_sdk) and standard
3-wire PWM servos on Raspberry Pi GPIO (default GPIO 12 to avoid I2S GPIO 18).
Applies EMA target filtering + slew-rate limiting for silky-smooth Y-axis motion.
"""

import glob
import math
import os
import time

import rclpy
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, HistoryPolicy, QoSProfile, ReliabilityPolicy
from std_msgs.msg import Bool, Float32

try:
    from dynamixel_sdk import COMM_SUCCESS, PacketHandler, PortHandler
    HAS_DYNAMIXEL = True
except ImportError:
    HAS_DYNAMIXEL = False


def _angle_to_duty_ns(angle_deg: float, min_angle: float = -45.0, max_angle: float = 45.0) -> int:
    """Map servo angle in degrees to standard 1.0–2.0 ms PWM pulse width in nanoseconds."""
    clamped = max(min_angle, min(max_angle, float(angle_deg)))
    span = max(1e-6, max_angle - min_angle)
    frac = (clamped - min_angle) / span
    return int(round(1_000_000 + frac * 1_000_000))


def _step_trapezoidal(
    current: float,
    velocity: float,
    target: float,
    max_speed: float,
    max_accel: float,
    dt: float,
) -> tuple[float, float]:
    """Advance one acceleration-limited trapezoidal motion step toward `target`."""
    err = target - current
    if abs(err) <= 0.08 and abs(velocity) <= max_accel * dt * 1.5:
        return target, 0.0
    direction = 1.0 if err > 0.0 else -1.0
    v_brake = math.sqrt(2.0 * max_accel * abs(err))
    v_desired = direction * min(max_speed, v_brake)
    max_dv = max_accel * dt
    dv = max(-max_dv, min(max_dv, v_desired - velocity))
    new_vel = velocity + dv
    new_pos = current + new_vel * dt
    if (err > 0.0 and new_pos >= target) or (err < 0.0 and new_pos <= target):
        return target, 0.0
    return new_pos, new_vel


class _SysfsHwPwm:
    """Zero-jitter Linux sysfs hardware PWM channel driver (/sys/class/pwm/pwmchip*/pwm0)."""

    PERIOD_NS = 20_000_000  # 50 Hz standard hobby servo frame

    def __init__(self, min_angle: float, max_angle: float):
        self.min_angle = min_angle
        self.max_angle = max_angle
        self._chan_dir = None
        self._enabled = False
        reasons: list[str] = []

        chips = sorted(glob.glob("/sys/class/pwm/pwmchip*"))
        if not chips:
            raise RuntimeError("No /sys/class/pwm/pwmchip* present (overlay missing or reboot needed)")

        for chip_dir in chips:
            chan_dir = os.path.join(chip_dir, "pwm0")
            if not os.path.isdir(chan_dir):
                export_path = os.path.join(chip_dir, "export")
                if not os.access(export_path, os.W_OK):
                    reasons.append(f"{chip_dir}: export not writable")
                    continue
                try:
                    with open(export_path, "w", encoding="ascii") as fh:
                        fh.write("0")
                except OSError as exc:
                    reasons.append(f"{chip_dir}: export failed ({exc})")
                    continue
                for _ in range(10):
                    if os.path.isdir(chan_dir):
                        break
                    time.sleep(0.02)
            duty_path = os.path.join(chan_dir, "duty_cycle")
            enable_path = os.path.join(chan_dir, "enable")
            period_path = os.path.join(chan_dir, "period")
            if not (os.path.isdir(chan_dir) and os.access(duty_path, os.W_OK) and os.access(enable_path, os.W_OK)):
                reasons.append(f"{chan_dir}: duty_cycle/enable not writable")
                continue
            try:
                with open(enable_path, "r", encoding="ascii") as fh:
                    cur_enable = fh.read().strip()
                if cur_enable == "1":
                    with open(enable_path, "w", encoding="ascii") as fh:
                        fh.write("0")
                with open(period_path, "w", encoding="ascii") as fh:
                    fh.write(str(self.PERIOD_NS))
                with open(duty_path, "w", encoding="ascii") as fh:
                    fh.write(str(_angle_to_duty_ns(0.0, self.min_angle, self.max_angle)))
                with open(enable_path, "w", encoding="ascii") as fh:
                    fh.write("1")
                self._chan_dir = chan_dir
                self._enabled = True
                return
            except OSError as exc:
                reasons.append(f"{chan_dir}: sysfs write failed ({exc})")
                continue
        raise RuntimeError("; ".join(reasons) or "No writable /sys/class/pwm/pwmchip*/pwm0 device found")

    def set_angle(self, angle_deg: float) -> None:
        if not self._chan_dir:
            return
        duty_ns = _angle_to_duty_ns(angle_deg, self.min_angle, self.max_angle)
        with open(os.path.join(self._chan_dir, "duty_cycle"), "w", encoding="ascii") as fh:
            fh.write(str(duty_ns))
        if not self._enabled:
            with open(os.path.join(self._chan_dir, "enable"), "w", encoding="ascii") as fh:
                fh.write("1")
            self._enabled = True

    def detach(self) -> None:
        if not self._chan_dir or not self._enabled:
            return
        try:
            with open(os.path.join(self._chan_dir, "enable"), "w", encoding="ascii") as fh:
                fh.write("0")
        except OSError:
            pass
        self._enabled = False

    def close(self) -> None:
        self.detach()


class SmoothServoNode(Node):
    """Subscribes to tilt angles (degrees) and drives the camera servo smoothly."""

    ADDR_OPERATING_MODE = 11
    ADDR_TORQUE_ENABLE = 64
    ADDR_GOAL_POSITION = 116

    def __init__(self):
        super().__init__("servo_node")

        self.declare_parameter("servo_type", "pwm")          # 'pwm' or 'dynamixel'
        self.declare_parameter("gpio_pin", 12)               # Hardware PWM0 (avoids GPIO 18 I2S)
        self.declare_parameter("device_name", "/dev/ttyUSB0")
        self.declare_parameter("baudrate", 57600)
        self.declare_parameter("dxl_id", 3)
        self.declare_parameter("protocol_version", 2.0)
        self.declare_parameter("center_position", 2048)
        self.declare_parameter("ticks_per_degree", 11.378)
        self.declare_parameter("min_angle", -45.0)
        self.declare_parameter("max_angle", 45.0)
        self.declare_parameter("invert_direction", False)
        self.declare_parameter("max_deg_per_sec", 25.0)       # Smooth glide speed limit
        self.declare_parameter("max_accel_deg_per_sec2", 65.0) # Trapezoidal acceleration limit
        self.declare_parameter("smooth_alpha", 0.25)          # EMA setpoint smoothing
        self.declare_parameter("detach_after_sec", 0.65)      # Detach PWM once settled
        self.declare_parameter("startup_selftest", True)
        self.declare_parameter("selftest_angle_deg", 25.0)

        self.servo_type = str(self.get_parameter("servo_type").value).lower()
        self.gpio_pin = int(self.get_parameter("gpio_pin").value)
        self.device_name = str(self.get_parameter("device_name").value)
        self.baudrate = int(self.get_parameter("baudrate").value)
        self.dxl_id = int(self.get_parameter("dxl_id").value)
        self.protocol_version = float(self.get_parameter("protocol_version").value)
        self.center_pos = int(self.get_parameter("center_position").value)
        self.ticks_per_deg = float(self.get_parameter("ticks_per_degree").value)
        self.min_angle = float(self.get_parameter("min_angle").value)
        self.max_angle = float(self.get_parameter("max_angle").value)
        self.invert = bool(self.get_parameter("invert_direction").value)
        self.max_deg_per_sec = max(5.0, float(self.get_parameter("max_deg_per_sec").value))
        self.max_accel = max(10.0, float(self.get_parameter("max_accel_deg_per_sec2").value))
        self.smooth_alpha = max(0.05, min(1.0, float(self.get_parameter("smooth_alpha").value)))
        self.detach_after_sec = max(0.05, float(self.get_parameter("detach_after_sec").value))
        self.startup_selftest = bool(self.get_parameter("startup_selftest").value)
        self.selftest_angle_deg = abs(float(self.get_parameter("selftest_angle_deg").value))

        self.target_angle = 0.0
        self.filtered_target = 0.0
        self.current_angle = 0.0
        self.current_velocity = 0.0
        self.last_written_angle = None

        self.backend = "simulated"
        self._pwm_kind = "simulated"
        self._is_software_pwm = False
        self._hw_pwm = None
        self._pwm_servo = None
        self._rpi_pwm = None
        self._pwm_detached = False
        self._settled_since = None
        self._last_write_time = 0.0
        self._port_handler = None
        self._packet_handler = None

        self._init_hardware()
        self._min_write_interval = 0.04 if self._is_software_pwm else 0.018

        selftest_qos = QoSProfile(
            history=HistoryPolicy.KEEP_LAST,
            depth=1,
            reliability=ReliabilityPolicy.RELIABLE,
            durability=DurabilityPolicy.TRANSIENT_LOCAL,
        )
        self.selftest_done_pub = self.create_publisher(
            Bool, "/trainerbot/servo_selftest_done", selftest_qos
        )
        self._selftest_phase_started = time.monotonic()
        self._selftest_hold_started = None
        if self.startup_selftest:
            self._selftest_phase = "WAIT"
            self.target_angle = 0.0
            self.get_logger().info(
                f"Starting servo startup self-test (+/-{self.selftest_angle_deg:.1f} deg sweep)..."
            )
        else:
            self._selftest_phase = "DONE"
            self.selftest_done_pub.publish(Bool(data=True))

        # Listen on primary and legacy topics for seamless compatibility
        self.sub_main = self.create_subscription(
            Float32, "/trainerbot/camera_tilt", self._tilt_callback, 10
        )
        self.sub_legacy = self.create_subscription(
            Float32, "/camera_tilt", self._tilt_callback, 10
        )

        # 50 Hz interpolation loop (0.02 s) for jitter-free motion
        self.dt = 0.02
        self.timer = self.create_timer(self.dt, self._update_servo_loop)
        self.get_logger().info(
            f"Smooth servo_node ready (backend={self.backend}/{self._pwm_kind}, slew={self.max_deg_per_sec} deg/s)"
        )

    def _init_hardware(self):
        if self.servo_type == "dynamixel" and HAS_DYNAMIXEL:
            if self._init_dynamixel():
                self.backend = "dynamixel"
                return
        if self._init_pwm():
            self.backend = "pwm"
            return
        self.get_logger().warn(
            "No physical servo backend available; running in simulated log mode."
        )

    def _init_dynamixel(self) -> bool:
        try:
            self._port_handler = PortHandler(self.device_name)
            self._packet_handler = PacketHandler(self.protocol_version)
            if not self._port_handler.openPort():
                self.get_logger().warn(f"Cannot open Dynamixel port {self.device_name}")
                return False
            if not self._port_handler.setBaudRate(self.baudrate):
                self.get_logger().warn(f"Cannot set Dynamixel baudrate {self.baudrate}")
                return False
            self._packet_handler.write1ByteTxRx(
                self._port_handler, self.dxl_id, self.ADDR_OPERATING_MODE, 3
            )
            res, err = self._packet_handler.write1ByteTxRx(
                self._port_handler, self.dxl_id, self.ADDR_TORQUE_ENABLE, 1
            )
            if res != COMM_SUCCESS or err != 0:
                self.get_logger().warn(f"Dynamixel torque enable failed (ID={self.dxl_id})")
                return False
            self._write_hardware(0.0)
            return True
        except Exception as exc:
            self.get_logger().warn(f"Dynamixel init error: {exc}")
            return False

    def _init_pwm(self) -> bool:
        try:
            self._hw_pwm = _SysfsHwPwm(self.min_angle, self.max_angle)
            self._pwm_kind = "hw_pwm"
            self._is_software_pwm = False
            return True
        except Exception as exc:
            self.get_logger().info(f"Sysfs hw_pwm unavailable ({exc}); checking pigpio/gpiozero.")

        try:
            from gpiozero import AngularServo
            try:
                from gpiozero.pins.pigpio import PiGPIOFactory
                factory = PiGPIOFactory()
                self._pwm_servo = AngularServo(
                    self.gpio_pin,
                    min_angle=self.min_angle,
                    max_angle=self.max_angle,
                    min_pulse_width=0.001,
                    max_pulse_width=0.002,
                    pin_factory=factory,
                )
                self._pwm_servo.angle = 0.0
                self._pwm_kind = "pigpio_hw"
                self._is_software_pwm = False
                return True
            except Exception:
                pass

            self._pwm_servo = AngularServo(
                self.gpio_pin,
                min_angle=self.min_angle,
                max_angle=self.max_angle,
                min_pulse_width=0.001,
                max_pulse_width=0.002,
            )
            self._pwm_servo.angle = 0.0
            self._pwm_kind = "sw_pwm"
            self._is_software_pwm = True
            self.get_logger().info(
                "Using anti-jitter throttled software PWM (for hardware silicon PWM on GPIO12 run: bash scripts/enable_hw_pwm.sh)."
            )
            return True
        except Exception as exc:
            self.get_logger().warn(
                f"gpiozero PWM init failed on GPIO{self.gpio_pin}: {exc}. "
                f"(On Ubuntu 24.04 Pi, run: sudo apt install -y python3-lgpio)"
            )

        try:
            import RPi.GPIO as GPIO
            GPIO.setmode(GPIO.BCM)
            GPIO.setup(self.gpio_pin, GPIO.OUT)
            self._rpi_pwm = GPIO.PWM(self.gpio_pin, 50)
            self._rpi_pwm.start(7.5)
            self._pwm_kind = "rpi_gpio_sw"
            self._is_software_pwm = True
            return True
        except Exception as exc:
            self.get_logger().warn(f"RPi.GPIO PWM init failed on GPIO{self.gpio_pin}: {exc}")
            return False

    def _tilt_callback(self, msg: Float32):
        if self._selftest_phase != "DONE":
            return
        angle = max(self.min_angle, min(self.max_angle, float(msg.data)))
        new_target = -angle if self.invert else angle
        if abs(new_target - self.target_angle) < 0.2:
            return
        self.target_angle = new_target
        self._settled_since = None

    def _advance_selftest(self):
        if self._selftest_phase == "DONE":
            return
        now = time.monotonic()
        if self._selftest_phase == "WAIT":
            if (now - self._selftest_phase_started) >= 0.3:
                up_angle = max(self.min_angle, min(self.max_angle, self.selftest_angle_deg))
                self.target_angle = -up_angle if self.invert else up_angle
                self._selftest_phase = "UP"
                self._selftest_hold_started = None
        elif self._selftest_phase == "UP":
            if abs(self.current_angle - self.target_angle) <= 1.0:
                if self._selftest_hold_started is None:
                    self._selftest_hold_started = now
                elif (now - self._selftest_hold_started) >= 0.25:
                    down_angle = max(self.min_angle, min(self.max_angle, -self.selftest_angle_deg))
                    self.target_angle = -down_angle if self.invert else down_angle
                    self._selftest_phase = "DOWN"
                    self._selftest_hold_started = None
        elif self._selftest_phase == "DOWN":
            if abs(self.current_angle - self.target_angle) <= 1.0:
                if self._selftest_hold_started is None:
                    self._selftest_hold_started = now
                elif (now - self._selftest_hold_started) >= 0.25:
                    self.target_angle = 0.0
                    self._selftest_phase = "CENTER"
                    self._selftest_hold_started = None
        elif self._selftest_phase == "CENTER":
            if abs(self.current_angle - self.target_angle) <= 1.0:
                self._selftest_phase = "DONE"
                self.get_logger().info("Servo startup self-test complete.")
                self.selftest_done_pub.publish(Bool(data=True))

    def _detach_pwm(self):
        """Stop PWM pulses once settled so software PWM doesn't buzz the servo."""
        if self._hw_pwm is not None:
            self._hw_pwm.detach()
        elif self._pwm_servo is not None:
            self._pwm_servo.detach()
        elif self._rpi_pwm is not None:
            self._rpi_pwm.ChangeDutyCycle(0.0)

    def _update_servo_loop(self):
        self._advance_selftest()
        now = time.monotonic()

        # 1. EMA setpoint smoothing + gentle acceleration-limited trapezoidal ramp
        self.filtered_target = (
            self.smooth_alpha * self.target_angle
            + (1.0 - self.smooth_alpha) * self.filtered_target
        )
        calibrating = self._selftest_phase != "DONE"
        active_slew = min(self.max_deg_per_sec, 18.0) if calibrating else self.max_deg_per_sec
        active_accel = min(self.max_accel, 40.0) if calibrating else self.max_accel

        self.current_angle, self.current_velocity = _step_trapezoidal(
            self.current_angle,
            self.current_velocity,
            self.filtered_target,
            active_slew,
            active_accel,
            self.dt,
        )

        settled = abs(self.target_angle - self.current_angle) <= 0.25 and abs(self.current_velocity) < 0.5
        min_step = 0.35 if self._is_software_pwm else 0.12
        should_flush_final = (
            settled
            and self.last_written_angle is not None
            and abs(self.target_angle - self.last_written_angle) >= 0.15
        )
        if should_flush_final or (
            (now - self._last_write_time) >= self._min_write_interval
            and (self.last_written_angle is None or abs(self.current_angle - self.last_written_angle) >= min_step)
        ):
            write_pos = self.target_angle if should_flush_final else self.current_angle
            self._write_hardware(write_pos)
            self.last_written_angle = write_pos
            self._last_write_time = now

        if settled and self._selftest_phase == "DONE" and self.backend == "pwm":
            detach_wait = 0.50 if self._is_software_pwm else self.detach_after_sec
            if self._settled_since is None:
                self._settled_since = now
            elif not self._pwm_detached and (now - self._settled_since) >= detach_wait:
                self._detach_pwm()
                self._pwm_detached = True
        else:
            self._settled_since = None

    def _write_hardware(self, angle_deg: float):
        self._pwm_detached = False
        self._settled_since = None
        if self.backend == "dynamixel" and self._packet_handler is not None:
            ticks = int(self.center_pos + angle_deg * self.ticks_per_deg)
            ticks = max(0, min(4095, ticks))
            self._packet_handler.write4ByteTxRx(
                self._port_handler, self.dxl_id, self.ADDR_GOAL_POSITION, ticks
            )
        elif self.backend == "pwm":
            if self._hw_pwm is not None:
                self._hw_pwm.set_angle(angle_deg)
            elif self._pwm_servo is not None:
                self._pwm_servo.angle = max(self.min_angle, min(self.max_angle, angle_deg))
            elif self._rpi_pwm is not None:
                # Map [-90..+90] deg to [2.5%..12.5%] duty cycle
                duty = 7.5 + (angle_deg / 90.0) * 5.0
                self._rpi_pwm.ChangeDutyCycle(max(2.5, min(12.5, duty)))
        else:
            self.get_logger().debug(f"[SIM SERVO] angle={angle_deg:+.2f} deg")

    def destroy_node(self):
        try:
            self._write_hardware(0.0)
            if self.backend == "dynamixel" and self._packet_handler is not None:
                self._packet_handler.write1ByteTxRx(
                    self._port_handler, self.dxl_id, self.ADDR_TORQUE_ENABLE, 0
                )
                self._port_handler.closePort()
            elif self._hw_pwm is not None:
                self._hw_pwm.close()
            elif self._pwm_servo is not None:
                self._pwm_servo.close()
            elif self._rpi_pwm is not None:
                import RPi.GPIO as GPIO
                self._rpi_pwm.stop()
                GPIO.cleanup(self.gpio_pin)
        except Exception:
            pass
        super().destroy_node()


def main(args=None):
    rclpy.init(args=args)
    node = SmoothServoNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    main()
