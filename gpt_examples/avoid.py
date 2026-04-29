import time
import signal

from kamoun_sound_paths import sound_effect_file

# Set when running this file directly; gpt_spider and others pass their own sonar instance
sonar = None

# Trig/echo: PiCrawler + Robot HAT (SunFounder); must be created before Picrawler() or other GPIO users
def create_sonar():
    """Build Ultrasonic (D2/D3). Current ``robot_hat`` has no top-level ``Sonar``; returns None on failure.

    If ``GPIOPinInUse`` occurs, some other code already took those pins (often Picrawler) — call this *before*
    ``Picrawler()``.
    """
    try:
        from gpiozero.exc import GPIOPinInUse
        from robot_hat import Pin, Ultrasonic
    except ImportError:
        return None
    try:
        return Ultrasonic(Pin("D2"), Pin("D3"))
    except (GPIOPinInUse, OSError) as e:
        print("Ultrasonic: pins busy or not available —", e)
        return None
    except Exception as e:
        # lgpio "GPIO busy" often means another process or a half-failed claim; do not leave pins dangling.
        print("Ultrasonic init error —", e)
        try:
            import gc

            gc.collect()
        except Exception:
            pass
        return None

alert_distance = 15  # Obstacle warning distance (cm)
speed = 70           # Movement speed

class Timeout(Exception):
    """Simple timeout for blocking hardware calls."""
    pass

def _alarm_handler(signum, frame):
    """Raise timeout when alarm signal is received."""
    raise Timeout()

def _init_sigalrm():
    """Used by standalone run only; avoid touching SIGALRM when this module is only imported for create_sonar."""
    signal.signal(signal.SIGALRM, _alarm_handler)

def safe_read_once(timeout_s=1):
    """Read distance once with timeout protection."""
    if sonar is None:
        return None
    try:
        signal.alarm(timeout_s)
        d = sonar.read()
        signal.alarm(0)  # Reset alarm
        return d
    except Timeout:
        signal.alarm(0)
        return None
    except Exception:
        signal.alarm(0)
        return None

def read_distance_filtered(n=5, gap=0.03, timeout_s=1):
    """Read multiple times and return median value (anti-noise)."""
    vals = []
    for _ in range(n):
        d = safe_read_once(timeout_s=timeout_s)
        if d is not None and d > 0:
            vals.append(d)
        time.sleep(gap)
    if not vals:
        return None
    vals.sort()
    # Return median
    return vals[len(vals) // 2]

def main():
    """Main loop for standalone obstacle avoidance."""
    distance = read_distance_filtered(n=5, gap=0.03, timeout_s=1)
    print("distance:", distance)

    if distance is None:
        time.sleep(0.15)
        return

    if distance <= alert_distance:
        # Obstacle detected: play sound and turn
        try:
            music.sound_play_threading(sound_effect_file("sign.wav"), volume=100)
        except Exception as e:
            print("sound error:", e)

        # Picrawler actions are 'action', 'speed'
        crawler.do_action('turn left', speed=speed)
        time.sleep(0.5)
    else:
        # Path clear: move forward
        crawler.do_action('forward', speed=speed)
        time.sleep(0.4)

if __name__ == "__main__":
    from picrawler import Picrawler
    from robot_hat import Music

    # Sonar first, then other GPIO (same order gpt_spider should use)
    sonar = create_sonar()
    if sonar is None:
        print("Ultrasonic sensor not found (or GPIO conflict), exiting.")
    else:
        music = Music()
        try:
            music.music_set_volume(100)
        except Exception as e:
            print("Volume set skipped:", e)
        try:
            from kamoun_sound_paths import play_sound_notify

            play_sound_notify(music, "bell.wav", volume=42)
        except Exception:
            pass
        crawler = Picrawler()
        _init_sigalrm()
        try:
            while True:
                main()
        except KeyboardInterrupt:
            print("\nStop.")
        finally:
            try:
                crawler.do_action("sit", speed=40)
                time.sleep(1.0)
            except Exception:
                pass