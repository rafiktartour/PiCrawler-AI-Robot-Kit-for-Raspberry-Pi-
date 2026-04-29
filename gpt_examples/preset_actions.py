
import os
from time import sleep
import random


def motion_speed() -> int:
    """Servo move speed 25–100 for do_action / do_step. Default 100 = fastest. Override: KAMOUN_MOTION_SPEED."""
    try:
        v = int((os.environ.get("KAMOUN_MOTION_SPEED") or "100").strip() or 100)
    except ValueError:
        v = 100
    return max(25, min(100, v))


def move_step_gap() -> float:
    """Seconds between forward/back leg cycles. Default short for snappy motion. KAMOUN_MOVE_STEP_GAP_SEC."""
    try:
        g = float((os.environ.get("KAMOUN_MOVE_STEP_GAP_SEC") or "0.06").strip() or 0.06)
    except ValueError:
        g = 0.06
    return max(0.0, min(1.5, g))


def line_motion_speed() -> int:
    """Forward/back line speed: defaults to KAMOUN_MOTION_SPEED (max 100). Override: KAMOUN_LINE_MOTION_SPEED."""
    try:
        v = int((os.environ.get("KAMOUN_LINE_MOTION_SPEED") or os.environ.get("KAMOUN_MOTION_SPEED") or "100").strip() or 100)
    except ValueError:
        v = 100
    return max(25, min(100, v))


def forward_step_gap() -> float:
    """Pause between forward/back steps — lower = faster striding. KAMOUN_FORWARD_GAP_SEC, else KAMOUN_MOVE_STEP_GAP_SEC, default 0.04."""
    try:
        raw = (os.environ.get("KAMOUN_FORWARD_GAP_SEC") or os.environ.get("KAMOUN_MOVE_STEP_GAP_SEC") or "0.04").strip() or "0.04"
        g = float(raw)
    except ValueError:
        g = 0.04
    return max(0.02, min(1.2, g))


def turn_step_gap() -> float:
    """Seconds between turn steps. KAMOUN_TURN_STEP_GAP_SEC."""
    try:
        g = float((os.environ.get("KAMOUN_TURN_STEP_GAP_SEC") or "0.05").strip() or 0.05)
    except ValueError:
        g = 0.05
    return max(0.0, min(1.5, g))


def gesture_speed() -> int:
    """Slightly below max for complex gestures if KAMOUN_GESTURE_SPEED unset (safer)."""
    try:
        v = int((os.environ.get("KAMOUN_GESTURE_SPEED") or "95").strip() or 95)
    except ValueError:
        v = 95
    return max(25, min(100, v))


def pose_speed() -> int:
    """Sit / stand: medium speed by default (not full KAMOUN_MOTION_SPEED). Override: KAMOUN_POSE_SPEED (25–100)."""
    try:
        v = int((os.environ.get("KAMOUN_POSE_SPEED") or "65").strip() or 65)
    except ValueError:
        v = 65
    return max(25, min(100, v))


BODY_LENGTH = 77
BODY_WIDTH = 77
BODY_DIAGONAL = 108.9
DELTA = 45 

def sit(spider):
    spider.do_action('sit', speed=pose_speed())


def stand(spider):
    spider.do_action('stand', speed=pose_speed())


def look_up(spider):
    # spider.do_action('look_up', speed=60)
    coords = [
        # stand
        [[45, 45, -50], [45, 0, -50], [45, 0, -50], [45, 45, -50]],
        [[45, 45, -76], [45, 0, -76], [45, 0, -38], [45, 45, -30]],
    ]

    for coord in coords:
        spider.do_step(coord, gesture_speed())


def look_down(spider):
    # spider.do_action('look_down', speed=60)
    coords = [
        # stand
        [[45, 45, -50], [45, 0, -50], [45, 0, -50], [45, 45, -50]],
        [[45, 45, -28], [45, 0, -40], [45, 0, -68], [45, 45, -76]],
    ]
    for coord in coords:
        spider.do_step(coord, gesture_speed())


def dance(spider, steps=None):
    # Perform a random sequence of dance-like moves
    dance_moves = [
        'wave_hand',
        'wave_right',
        'bow',
        'curtsy',
        'celebrate',
        'peekaboo',
        'applause',
        'stretch',
        'side_step',
        'excited',
        'nod',
        'shake_head',
        'fighting',
        'warm_up',
        'push_up',
        'stand',
        'sit',
    ]
    num_moves = random.randint(3, 6)
    for _ in range(num_moves):
        move = random.choice(dance_moves)
        if move in actions_dict:
            actions_dict[move](spider)
            sleep(0.5)



def _swap_front_legs_pose(frame):
    """
    Picrawler leg order: [right front, left front, left rear, right rear] — each [x, y, z].

    ``wave_hand`` animates **left front** (index 1). For ``wave_right`` we need that motion on
    **right front** (index 0), so we swap only the two front leg pose vectors.
    """
    if not frame or len(frame) < 2:
        return frame
    rf, lf = frame[0], frame[1]
    tail = list(frame[2:]) if len(frame) > 2 else []
    return [lf, rf] + tail


# Shared wave motion (left front leads); ``wave_right`` uses the same frames with RF/LF swapped.
_WAVE_LEFT_FRAMES = [
    [[45, 45, -70], [50, 40, 120], [45, 0, -60], [45, 45, -30]],
    [[45, 45, -70], [-20, 60, 120], [45, 0, -60], [45, 45, -30]],
    [[45, 45, -70], [50, 40, 120], [45, 0, -60], [45, 45, -30]],
    [[45, 45, -70], [-20, 60, 120], [45, 0, -60], [45, 45, -30]],
    [[45, 45, -70], [50, 40, 120], [45, 0, -60], [45, 45, -30]],
    [[45, 45, -70], [-20, 60, 120], [45, 0, -60], [45, 45, -30]],
]

_WAVE_RETURN_STAND = [
    [[45, 45, -50], [45, 0, -30], [45, 0, -50], [45, 45, -50]],
    [[45, 45, -50], [45, 0, -40], [45, 0, -50], [45, 45, -50]],
    [[45, 45, -50], [45, 0, -50], [45, 0, -50], [45, 45, -50]],
]

# Two-step prep: same family as ``side_step`` nudge_l, then a deeper left bias so rears share load
# before the right front copies the (aggressive) left-front wave trajectory.
_WAVE_RIGHT_PREP = [
    [[40, 12, -52], [48, 38, -52], [48, 38, -52], [40, 12, -52]],
    [[34, 6, -60], [52, 44, -62], [50, 42, -64], [34, 6, -60]],
]


def _wave_right_adjust_swapped(frame):
    """After RF/LF swap: soften RF peak lift and Y reach — RF mechanics differ from LF for same coords."""
    s = _swap_front_legs_pose(frame)
    if not s or len(s) < 1 or len(s[0]) < 3:
        return s
    rf = list(s[0])
    z = float(rf[2])
    if z > 82.0:
        # Cap peak height; blend down excess above cap (was often ~120 from LF wave).
        cap = 94.0
        if z > cap:
            rf[2] = int(round(cap + (z - cap) * 0.42))
        else:
            rf[2] = int(round(z))
    else:
        rf[2] = int(round(z))
    if len(rf) >= 2:
        y = float(rf[1])
        if y > 52.0:
            rf[1] = int(round(y - 10.0))
        elif y < -28.0:
            rf[1] = int(round(y + 8.0))
        else:
            rf[1] = int(round(y))
    out = [rf]
    for leg in s[1:]:
        out.append(list(leg))
    return out


def wave_hand(spider):
    stand = [
        [[45, 45, -50], [45, 0, -50], [45, 0, -50], [45, 45, -50]],
    ]

    for coord in stand:
        spider.do_step(coord, 80)
    for coord in _WAVE_LEFT_FRAMES:
        spider.do_step(coord, 90)
    for coord in _WAVE_RETURN_STAND:
        spider.do_step(coord, 80)


def wave_right(spider):
    """Right-front wave: two-step weight shift, softened swapped path, slower first lifts."""
    stand = [
        [[45, 45, -50], [45, 0, -50], [45, 0, -50], [45, 45, -50]],
    ]
    seq = [_wave_right_adjust_swapped(f) for f in _WAVE_LEFT_FRAMES]
    for coord in stand:
        spider.do_step(coord, 80)
    speeds_prep = (72, 74)
    for i, coord in enumerate(_WAVE_RIGHT_PREP):
        spider.do_step(coord, speeds_prep[min(i, len(speeds_prep) - 1)])
    sleep(0.22)
    for i, coord in enumerate(seq):
        spd = 72 if i < 2 else 86
        spider.do_step(coord, spd)
    for coord in _WAVE_RETURN_STAND:
        spider.do_step(coord, 80)


def double_wave(spider):
    """Wave with the left front, then the right front (full ``wave_hand`` + ``wave_right``)."""
    wave_hand(spider)
    sleep(0.08)
    wave_right(spider)


def beckon(spider):
    stand = [
        [[45, 45, -50], [45, 0, -50], [45, 0, -50], [45, 45, -50]],
    ]

    beckon = [
        [[45, 45, -70], [10, 60, 120], [45, 0, -60], [45, 45, -30]],
        [[45, 45, -70], [10, 60, 50], [45, 0, -60], [45, 45, -30]],
        [[45, 45, -70], [10, 60, 120], [45, 0, -60], [45, 45, -30]],
        [[45, 45, -70], [10, 60, 50], [45, 0, -60], [45, 45, -30]],
        [[45, 45, -70], [10, 60, 120], [45, 0, -60], [45, 45, -30]],
        [[45, 45, -70], [10, 60, 50], [45, 0, -60], [45, 45, -30]],
    ]

    return_stand = [
        [[45, 45, -50], [45, 0, -30], [45, 0, -50], [45, 45, -50]],
        [[45, 45, -50], [45, 0, -40], [45, 0, -50], [45, 45, -50]],
        [[45, 45, -50], [45, 0, -50], [45, 0, -50], [45, 45, -50]],
    ]

    for coord in stand:
        spider.do_step(coord, 80)
    for coord in beckon:
        spider.do_step(coord, 90)
    for coord in return_stand:
        spider.do_step(coord, 80)


def shake_hand(spider):
    ready = [
        [[45, 45, -50], [45, 0, -50], [45, 0, -50], [45, 45, -50]],
        [[45, 45, -65], [5, 280, 80], [45, 0, -60], [45, 45, -40]],
    ]

    shake_hand = [
        [[45, 45, -65], [5, 280, 100], [45, 0, -60], [45, 45, -40]],
        [[45, 45, -65], [5, 280, -10], [45, 0, -60], [45, 45, -40]],
        [[45, 45, -65], [5, 280, 100], [45, 0, -60], [45, 45, -40]],
        [[45, 45, -65], [5, 280, -10], [45, 0, -60], [45, 45, -40]],
        [[45, 45, -65], [5, 280, 100], [45, 0, -60], [45, 45, -40]],
        [[45, 45, -65], [5, 280, -10], [45, 0, -60], [45, 45, -40]],
        [[45, 45, -65], [5, 100, 10], [45, 0, -60], [45, 45, -40]],
        [[45, 45, -65], [5, 100, 10], [45, 0, -60], [45, 45, -40]],
    ]

    return_stand = [
        [[45, 45, -50], [45, 0, -30], [45, 0, -50], [45, 45, -50]],
        [[45, 45, -50], [45, 0, -40], [45, 0, -50], [45, 45, -50]],
        [[45, 45, -50], [45, 0, -50], [45, 0, -50], [45, 45, -50]],
    ]

    for coord in ready:
        spider.do_step(coord, 80)
    sleep(.2)
    for coord in shake_hand:
        spider.do_step(coord, 82)
    for coord in return_stand:
        spider.do_step(coord, 80)


def fighting(spider):
    ready = [
        # stand
        [[45, 45, -50], [45, 0, -50], [45, 0, -50], [45, 45, -50]],
        # fighting ready
        [[45, 45, -40], [45, 0, -40], [50, 20, -20], [45, 45, -50]],
        [[45, 45, -40], [45, 0, -40], [40, 20, -45], [45, 45, -50]],
        [[45, 45, -40], [45, 0, -40], [60, 40, -60], [45, 45, -40]],
        #
        [[45, 45, -40], [45, 30, -30], [60, 40, -60], [45, 45, -40]],
        [[45, 45, -30], [45, 30, -30], [60, 40, -60], [60, 40, -60]],
    ]

    twist_butt = [
        # twist butt
        [[55, 7, -30], [19, 48, -30], [77, 12, -60], [36, 63, -60]],
        [[19, 48, -30], [55, 7, -30], [36, 63, -60], [77, 12, -60]],
        #
        [[55, 7, -30], [19, 48, -30], [77, 12, -60], [36, 63, -60]],
        [[19, 48, -30], [55, 7, -30], [36, 63, -60], [77, 12, -60]],
        #      
        [[40, 30, -30], [40, 30, -30], [60, 40, -60], [60, 40, -60]],
        # shrink
        [[40, 60, -30], [40, 60, -30], [60, 10, -60], [60, 10, -60]],
    ]

    pounce_bite = [
        [[40, 40, -60], [20, 60, 110], [60, 60, -60], [60, 60, -60]],
        [[40, 40, -40], [20, 30, -40], [60, 60, -60], [60, 60, -60]],
        [[20, 60, 110], [20, 30, -60], [60, 60, -60], [60, 60, -60]],
        [[20, 30, -40], [20, 30, -40], [60, 60, -60], [60, 60, -60]],
    ]

    return_stand = [
        [[45, 45, -50], [45, 0, -30], [45, 0, -50], [45, 45, -50]],
        [[45, 45, -50], [45, 0, -40], [45, 0, -50], [45, 45, -50]],
        [[45, 45, -50], [45, 0, -50], [45, 0, -50], [45, 45, -50]],
    ]

    for coord in ready:
        spider.do_step(coord, 80)
    for coord in twist_butt:
        spider.do_step(coord, 82)
    sleep(0.2)
    for coord in pounce_bite:
        spider.do_step(coord, 100)
    sleep(1)
    for coord in return_stand:
        spider.do_step(coord, 82)


def excited(spider):
    stand = [
        # stand
        [[45, 45, -50], [45, 0, -50], [45, 0, -50], [45, 45, -50]],
    ]

    up_down = [
        # [[45, 45, -30], [45, 0, -30], [45, 0, -30], [45, 45, -30]],
        # [[45, 45, -80], [45, 0, -80], [45, 0, -80], [45, 45, -80]],
        # [[45, 45, -30], [45, 0, -30], [45, 0, -30], [45, 45, -30]],
        # [[45, 45, -80], [45, 0, -80], [45, 0, -80], [45, 45, -80]],
        # [[45, 45, -30], [45, 0, -30], [45, 0, -30], [45, 45, -30]],
        # [[45, 45, -80], [45, 0, -80], [45, 0, -80], [45, 45, -80]],

        [[45, 45, -30], [45, 0, -30], [45, 0, -30], [45, 45, -30]],
        [[45, 45, -65], [45, 0, -65], [45, 0, -65], [45, 45, -65]],
        [[45, 45, -70], [45, 0, -70], [45, 0, -70], [45, 45, -70]],

        [[45, 45, -30], [45, 0, -30], [45, 0, -30], [45, 45, -30]],
        [[45, 45, -65], [45, 0, -65], [45, 0, -65], [45, 45, -65]],
        [[45, 45, -75], [45, 0, -75], [45, 0, -75], [45, 45, -75]],

        [[45, 45, -30], [45, 0, -30], [45, 0, -30], [45, 45, -30]],
        [[45, 45, -65], [45, 0, -65], [45, 0, -65], [45, 45, -65]],
        [[45, 45, -80], [45, 0, -80], [45, 0, -80], [45, 45, -80]],
    ]

    return_stand = [
        [[45, 45, -30], [45, 0, -30], [45, 0, -30], [45, 45, -30]],
        [[45, 45, -65], [45, 0, -65], [45, 0, -65], [45, 45, -65]],
        [[45, 45, -50], [45, 0, -50], [45, 0, -50], [45, 45, -50]],
    ]

    for coord in stand:
        spider.do_step(coord, 80)
    for coord in up_down:
        spider.do_step(coord, 95)
    for coord in return_stand:
        spider.do_step(coord, 80)

def play_dead(spider):
    sit = [
        # stand
        [[45, 45, -50], [45, 0, -50], [45, 0, -50], [45, 45, -50]],
        #
        [[45, 45, -10], [45, 0, -10], [45, 0, -10], [45, 45, -10]],
    ]

    play_dead = [
        [[45, 45, 100], [45, 45, 100], [45, 45, 100], [45, 45, 100]],
        #
        [[45, 35, 60], [35, 45, 80], [35, 45, 80], [45, 35, 60]],
        [[35, 45, 80], [45, 35, 60], [45, 35, 60], [35, 45, 80]],
        [[45, 35, 60], [35, 45, 80], [35, 45, 80], [45, 35, 60]],
        [[35, 45, 80], [45, 35, 60], [45, 35, 60], [35, 45, 80]],
        [[45, 35, 60], [35, 45, 80], [35, 45, 80], [45, 35, 60]],
        [[35, 45, 80], [45, 35, 60], [45, 35, 60], [35, 45, 80]],
        [[45, 35, 60], [35, 45, 80], [35, 45, 80], [45, 35, 60]],
        [[35, 45, 80], [45, 35, 60], [45, 35, 60], [35, 45, 80]],
        [[45, 35, 60], [35, 45, 80], [35, 45, 80], [45, 35, 60]],
        [[35, 45, 80], [45, 35, 60], [45, 35, 60], [35, 45, 80]],
        #
        [[45, 45, 100], [45, 45, 100], [45, 45, 100], [45, 45, 100]],
    ]

    return_stand = [
        [[45, 45, -50], [45, 0, -50], [45, 0, -50], [45, 45, -50]],
    ]

    for coord in sit:
        spider.do_step(coord, 60)
    for coord in play_dead:
        spider.do_step(coord, 85)
    for coord in return_stand:
        spider.do_step(coord, 60)


def nod(spider):
    stand = [
        # stand
        [[45, 45, -50], [45, 0, -50], [45, 0, -50], [45, 45, -50]],
    ]

    nod = [
        [[45, 45, -80], [45, 0, -50], [45, 0, -20], [45, 45, -30]],
        [[45, 45, -20], [45, 0, -36], [45, 20, -52], [40, 20, -80]],
        [[45, 45, -80], [45, 0, -50], [45, 0, -20], [45, 45, -30]],
        [[45, 45, -20], [45, 0, -36], [45, 20, -52], [40, 20, -80]],
        [[45, 45, -80], [45, 0, -50], [45, 0, -20], [45, 45, -30]],
    ]

    return_stand = [
        [[45, 45, -80], [45, 0, -50], [45, 0, -40], [45, 45, -40]],
        [[45, 45, -60], [45, 0, -50], [45, 0, -40], [45, 45, -40]],
        [[45, 45, -50], [45, 0, -50], [45, 0, -50], [45, 45, -50]],
    ]

    for coord in stand:
        spider.do_step(coord, 60)
    for coord in nod:
        spider.do_step(coord, 70)
    sleep(.2)
    for coord in return_stand:
        spider.do_step(coord, 80)
    sleep(1)


def shake_head(spider):
    ready = [
        # stand
        # [[45, 45, -50], [45, 0, -50], [45, 20, -50], [45, 45, -50]],
        # [[45, 45, -50], [45, 20, -30], [45, 20, -50], [45, 45, -50]],
        # [[45, 45, -50], [45, 45, -50], [45, 20, -50], [45, 45, -50]],

        [[45, 45, -50], [45, 20, -50], [45, 0, -50], [45, 45, -50]],
        [[45, 45, -50], [45, 20, -50], [45, 20, -30], [45, 45, -50]],
        [[45, 45, -50], [45, 20, -50], [45, 45, -50], [45, 45, -50]],
    ]

    twist_butt = [
        # twist butt
        [[55, 7, -50], [19, 48, -50], [77, 12, -50], [36, 63, -50]],
        [[19, 48, -50], [55, 7, -50], [36, 63, -50], [77, 12, -50]],
        #
        [[51, 15, -50], [27, 43, -50], [72, 22, -50], [45, 56, -50]],
        [[27, 43, -50], [51, 15, -50], [45, 56, -50], [72, 22, -50]],
        #
        [[45, 45, -50], [45, 45, -50], [45, 45, -50], [45, 45, -50]],
    ]

    return_stand = [
        # [[45, 45, -50], [45, 20, -30], [45, 0, -50], [45, 45, -50]],
        # [[45, 45, -50], [45, 0, -50], [45, 0, -50], [45, 45, -50]],

        [[45, 45, -50], [45, 0, -50], [45, 20, -30], [45, 45, -50]],
        [[45, 45, -50], [45, 0, -50], [45, 0, -50], [45, 45, -50]],
    ]

    for coord in ready:
        spider.do_step(coord, 80)
    for coord in twist_butt:
        spider.do_step(coord, 90)
    sleep(.5)
    for coord in return_stand:
        spider.do_step(coord, 82)


def look_left(spider):
    stand = [
        [[45, 45, -50], [45, 0, -50], [45, 0, -50], [45, 45, -50]],
    ]

    look_left = [
        [[45, 0, -50], [45, 45, -50], [45, 45, -50], [45, 0, -50]],
        [[0, 45, -50], [45, 45, -50], [45, 45, -50], [45, 0, -50]],
        [[0, 45, -50], [45, 45, -35], [45, 45, -50], [45, 0, -50]],
        [[45, 45, -50], [45, 0, -50], [45, 0, -50], [45, 45, -50]],
    ]

    for coord in stand:
        spider.do_step(coord, 80)
    for coord in look_left:
        spider.do_step(coord, 80)


def look_right(spider):
    stand = [
        [[45, 45, -50], [45, 0, -50], [45, 0, -50], [45, 45, -50]],
    ]

    look_right = [
        [[45, 45, -50], [45, 0, -50], [45, 0, -50], [45, 45, -50]],
        [[45, 45, -50], [0, 45, -50], [45, 0, -50], [45, 45, -50]],
        [[45, 45, -35], [0, 45, -50], [45, 0, -50], [45, 45, -50]],
        [[45, 0, -50], [45, 45, -50], [45, 45, -50], [45, 0, -50]],
    ]

    for coord in stand:
        spider.do_step(coord, 80)
    for coord in look_right:
        spider.do_step(coord, 80)


def warm_up(spider):
    stand = [
        [[45, 45, -50], [45, 0, -50], [45, 0, -50], [45, 45, -50]],
        [[45, 45, -50], [45, 45, -50], [45, 45, -50], [45, 45, -50]],
    ]

    # left_right.append(spider.move_list.rotate_body_absolute_x(-25))
    left_right = [
        [[45, 37, -85], [45, 37, -14], [45, 37, -14], [45, 37, -85]],
        [[45, 45, -50], [45, 45, -50], [45, 45, -50], [45, 45, -50]],
        [[45, 37, -85], [45, 37, -14], [45, 37, -14], [45, 37, -85]],
        [[45, 45, -50], [45, 45, -50], [45, 45, -50], [45, 45, -50]],
        #
        [[45, 37, -14], [45, 37, -85], [45, 37, -85], [45, 37, -14]],
        [[45, 45, -50], [45, 45, -50], [45, 45, -50], [45, 45, -50]],
        [[45, 37, -14], [45, 37, -85], [45, 37, -85], [45, 37, -14]],
        [[45, 45, -50], [45, 45, -50], [45, 45, -50], [45, 45, -50]],
    ]

    clockwise = []
    clockwise.append(spider.move_list.move_body_absolute(0, 25, 10))
    clockwise.append(spider.move_list.move_body_absolute(12.5, 21.65, 10))
    clockwise.append(spider.move_list.move_body_absolute(21.65, 12.5, 10))
    clockwise.append(spider.move_list.move_body_absolute(25, 0, 10))
    clockwise.append(spider.move_list.move_body_absolute(21.65, -12.5, 10))
    clockwise.append(spider.move_list.move_body_absolute(12.5, -21.65, 10))
    clockwise.append(spider.move_list.move_body_absolute(0, -25, 10))
    clockwise.append(spider.move_list.move_body_absolute(-12.5, -21.65, 10))
    clockwise.append(spider.move_list.move_body_absolute(-21.65, -12.5, 10))
    clockwise.append(spider.move_list.move_body_absolute(-25, 0, 10))
    clockwise.append(spider.move_list.move_body_absolute(-21.65, 12.5, 10))
    clockwise.append(spider.move_list.move_body_absolute(-12.5, 21.65, 10))
    clockwise.append(spider.move_list.move_body_absolute(0, 25, 10))

    anticlockwise = []
    anticlockwise.append(spider.move_list.move_body_absolute(0, 25, 10))
    anticlockwise.append(spider.move_list.move_body_absolute(-12.5, 21.65, 10))
    anticlockwise.append(spider.move_list.move_body_absolute(-21.65, 12.5, 10))
    anticlockwise.append(spider.move_list.move_body_absolute(-25, 0, 10))
    anticlockwise.append(spider.move_list.move_body_absolute(-21.65, -12.5, 10))
    anticlockwise.append(spider.move_list.move_body_absolute(-12.5, -21.65, 10))
    anticlockwise.append(spider.move_list.move_body_absolute(0, -25, 10))
    anticlockwise.append(spider.move_list.move_body_absolute(12.5, -21.65, 10))
    anticlockwise.append(spider.move_list.move_body_absolute(21.65, -12.5, 10))
    anticlockwise.append(spider.move_list.move_body_absolute(25, 0, 10))
    anticlockwise.append(spider.move_list.move_body_absolute(21.65, 12.5, 10))
    anticlockwise.append(spider.move_list.move_body_absolute(12.5, 21.65, 10))
    anticlockwise.append(spider.move_list.move_body_absolute(0, 25, 10))

    return_stand = [
        [[45, 45, -50], [45, 45, -40], [45, 0, -50], [45, 45, -50]],
        [[45, 45, -50], [45, 0, -50], [45, 0, -50], [45, 45, -50]],
    ]

    for coord in stand:
        spider.do_step(coord, 80)
    sleep(0.5)
    for coord in left_right:
        spider.do_step(coord, 75)
    sleep(.3)
    for coord in clockwise:
        spider.do_step(coord, 90)
    sleep(.3)
    for coord in anticlockwise:
        spider.do_step(coord, 90)
    sleep(.3)
    for coord in return_stand:
        spider.do_step(coord, 80)


def pushup_speed(requested) -> int:
    """KAMOUN_PUSHUP_SPEED 25-100, else use requested from LLM, else high default for snappy reps."""
    try:
        envv = (os.environ.get("KAMOUN_PUSHUP_SPEED") or "").strip()
        if envv and envv.isdigit():
            v = int(envv)
            if 25 <= v <= 100:
                return v
    except (ValueError, TypeError):
        pass
    try:
        r = int(requested) if requested is not None else 0
    except (TypeError, ValueError):
        r = 0
    if 25 <= r <= 100:
        return r
    return max(85, gesture_speed(), min(100, motion_speed()))


def pushup_gap_sec() -> float:
    """Short pause only after servos start moving; lower = faster reps. KAMOUN_PUSHUP_GAP_SEC, default 0.09."""
    try:
        g = float((os.environ.get("KAMOUN_PUSHUP_GAP_SEC") or "0.09").strip() or 0.09)
    except ValueError:
        g = 0.09
    return max(0.05, min(0.4, g))


def push_up(spider, speed=None, repeat=None):
    """
    Quadruped "push-up": hold rear on the ground, **lower front** (chest toward ground), then **press to plank** (up).
    Uses a larger Z delta than the old 50/90/50 pattern so it looks like a real rep, and defaults to fast
    motion speed with minimal gap between down/up (override with KAMOUN_PUSHUP_SPEED / KAMOUN_PUSHUP_GAP_SEC).

    Args:
        speed: 25-100, optional (default: fast, see pushup_speed)
        repeat: reps; default from KAMOUN_PUSHUP_REPS or 3
    """
    if repeat is None:
        try:
            repeat = int((os.environ.get("KAMOUN_PUSHUP_REPS") or "3").strip() or 3)
        except ValueError:
            repeat = 3
    repeat = max(1, min(12, int(repeat)))
    sp = pushup_speed(speed)
    gap = pushup_gap_sec()

    # "Plank" / arms extended — body up: front z less negative, rear support stable
    plank = [
        [80, 0, -44],
        [80, 0, -44],
        [0, 120, -52],
        [0, 120, -52],
    ]
    # Bottom: chest/shoulders go lower — more negative z on front (clear arc vs plank)
    bottom = [
        [80, 0, -90],
        [80, 0, -90],
        [0, 120, -64],
        [0, 120, -64],
    ]

    # Start in plank, then for each rep: go down, then press up to plank (the real push-up phasing)
    spider.do_step(plank, sp)
    sleep(gap)
    for _ in range(repeat):
        spider.do_step(bottom, sp)
        sleep(gap)
        spider.do_step(plank, sp)
        sleep(gap)


def handwork(spider, speed=50, repeat=2):
    """
    Perform hand gestures.

    Compared with the original version, the motion range is reduced
    to avoid a large sudden jump that may cause the Pi to freeze.

    Args:
        speed: action speed
        repeat: how many times to repeat the hand gesture sequence
    """
    try:
        base = spider.move_list['sit'][0]
    except Exception:
        return

    # If no valid sit pose is available, skip this action safely
    if not base or len(base) < 4:
        return

    # Create gesture poses based on the built-in sit pose
    # Original offset was [0, 50, 80], which was too aggressive
    # Reduced to [0, 28, 45] to keep it expressive but safer
    left_hand = spider.mix_step(base, 0, [0, 28, 45])
    right_hand = spider.mix_step(base, 1, [0, 28, 45])
    two_hand = spider.mix_step(left_hand, 1, [0, 28, 45])

    # Repeat the gesture sequence for better stage/show effect
    for _ in range(repeat):
        spider.do_step(left_hand, speed)
        sleep(0.35)

        spider.do_step(two_hand, speed)
        sleep(0.35)

        spider.do_step(right_hand, speed)
        sleep(0.35)


def twist(spider, speed=80, repeat=2):
    """
    Perform a body twisting motion.

    This version keeps the visual effect close to the original,
    but uses a cleaner base-step construction to avoid shared-list issues.

    Args:
        speed: action speed
        repeat: how many times to repeat the full twist sequence
    """
    # Use independent lists for each leg
    base = [[50, 50, -80] for _ in range(4)]

    for _ in range(repeat):
        for i in range(4):
            for inc in range(30, 60, 10):
                # Raise and lower part of the body to simulate twisting
                rise = [50, 50, (-80 + inc * 0.5)]
                drop = [50, 50, (-80 - inc)]

                # Copy base pose for this frame
                step = [p[:] for p in base]

                # Apply mirrored rise/drop pattern
                step[i] = rise
                step[(i + 2) % 4] = drop
                step[(i + 1) % 4] = rise
                step[(i - 1) % 4] = drop

                spider.do_step(step, speed)
                sleep(0.04)


def swimming(spider, speed=100, loops=100):
    """
    Perform a swimming-like motion.

    This action is intentionally kept fast because you confirmed
    that speed 100 looks best and is relatively stable on your setup.

    Note:
        The robot is expected to perform this motion while lying down.

    Args:
        speed: action speed
        loops: number of frames in the swimming sequence
    """
    for i in range(loops):
        spider.do_step(
            [
                [100 - i, i, 0],
                [100 - i, i, 0],
                [0, 120, -60 + i / 5],
                [0, 100, -40 - i / 5]
            ],
            speed
        )
        sleep(0.01)


def _int_speed(speed) -> int:
    if speed is None:
        return motion_speed()
    try:
        if isinstance(speed, (int, float)):
            v = int(speed)
        else:
            s = str(speed).strip()
            v = int(s) if s.isdigit() else motion_speed()
    except (TypeError, ValueError):
        return motion_speed()
    return max(25, min(100, v))


def _int_steps(steps) -> int:
    if isinstance(steps, (int, float)):
        return max(1, int(steps))
    if isinstance(steps, str) and steps.strip().isdigit():
        return max(1, int(steps.strip()))
    return 1


def move(spider, steps=1, speed=None):
    # Move forward a number of steps
    sp = line_motion_speed() if speed is None else _int_speed(speed)
    n = _int_steps(steps)
    gap = forward_step_gap()
    for _ in range(n):
        spider.do_action("forward", speed=sp)
        if gap > 0:
            sleep(gap)

def turn_left(spider, steps=1, speed=None):
    sp = _int_speed(speed)
    n = _int_steps(steps)
    gap = turn_step_gap()
    for _ in range(n):
        spider.do_action("turn left", speed=sp)
        if gap > 0:
            sleep(gap)

def turn_right(spider, steps=1, speed=None):
    sp = _int_speed(speed)
    n = _int_steps(steps)
    gap = turn_step_gap()
    for _ in range(n):
        spider.do_action("turn right", speed=sp)
        if gap > 0:
            sleep(gap)

def back(spider, steps=1, speed=None):
    sp = line_motion_speed() if speed is None else _int_speed(speed)
    n = _int_steps(steps)
    gap = forward_step_gap()
    for _ in range(n):
        spider.do_action("backward", speed=sp)
        if gap > 0:
            sleep(gap)


def bow(spider):
    """Polite forward bow: lower the body, hold briefly, return to stand."""
    stand = [
        [[45, 45, -50], [45, 0, -50], [45, 0, -50], [45, 45, -50]],
    ]
    dip = [
        [[48, 48, -72], [48, 0, -68], [44, 0, -48], [44, 48, -65]],
        [[50, 50, -82], [50, 0, -76], [42, 0, -44], [42, 50, -72]],
    ]
    return_stand = [
        [[48, 48, -62], [48, 0, -58], [44, 0, -48], [44, 48, -58]],
        [[45, 45, -50], [45, 0, -50], [45, 0, -50], [45, 45, -50]],
    ]
    for coord in stand:
        spider.do_step(coord, 75)
    for coord in dip:
        spider.do_step(coord, 70)
    sleep(0.4)
    for coord in return_stand:
        spider.do_step(coord, 78)


def curtsy(spider):
    """Light side-weight dip (playful “curtsy” without needing a humanoid pelvis)."""
    stand = [
        [[45, 45, -50], [45, 0, -50], [45, 0, -50], [45, 45, -50]],
    ]
    pose = [
        [[46, 46, -58], [44, 0, -56], [42, 12, -55], [48, 40, -62]],
        [[48, 50, -68], [46, 0, -62], [40, 14, -50], [46, 52, -70]],
    ]
    return_stand = [
        [[46, 46, -54], [45, 0, -52], [43, 6, -52], [46, 46, -56]],
        [[45, 45, -50], [45, 0, -50], [45, 0, -50], [45, 45, -50]],
    ]
    for coord in stand:
        spider.do_step(coord, 78)
    for coord in pose:
        spider.do_step(coord, 72)
    sleep(0.28)
    for coord in return_stand:
        spider.do_step(coord, 76)


def celebrate(spider):
    """Victory / cheer: both fronts up briefly, then a short bounce."""
    stand = [
        [[45, 45, -50], [45, 0, -50], [45, 0, -50], [45, 45, -50]],
    ]
    arms_up = [
        [[52, 46, 108], [50, 6, 108], [45, 0, -56], [45, 45, -36]],
    ]
    bounce = [
        [[48, 44, -40], [48, 4, -40], [48, 4, -40], [48, 44, -40]],
        [[48, 44, -68], [48, 4, -68], [48, 4, -68], [48, 44, -68]],
        [[48, 44, -42], [48, 4, -42], [48, 4, -42], [48, 44, -42]],
    ]
    return_stand = [
        [[45, 45, -50], [45, 0, -50], [45, 0, -50], [45, 45, -50]],
    ]
    for coord in stand:
        spider.do_step(coord, 78)
    for coord in arms_up:
        spider.do_step(coord, 85)
    sleep(0.2)
    for coord in bounce:
        spider.do_step(coord, 92)
    sleep(0.12)
    for coord in return_stand:
        spider.do_step(coord, 80)


def peekaboo(spider):
    """Fronts tuck slightly together, brief “peek”, then return (gentle — wide robots: watch clearance)."""
    stand = [
        [[45, 45, -50], [45, 0, -50], [45, 0, -50], [45, 45, -50]],
    ]
    hide = [
        [[47, 47, -48], [43, 2, -48], [43, 2, -48], [47, 47, -48]],
        [[49, 49, -46], [41, 0, -46], [41, 0, -46], [49, 49, -46]],
    ]
    peek = [
        [[44, 44, -56], [46, 0, -54], [46, 0, -54], [44, 44, -56]],
    ]
    for coord in stand:
        spider.do_step(coord, 78)
    for coord in hide:
        spider.do_step(coord, 70)
    sleep(0.22)
    for coord in peek:
        spider.do_step(coord, 76)
    sleep(0.38)
    for coord in hide:
        spider.do_step(coord, 72)
    sleep(0.12)
    for coord in stand:
        spider.do_step(coord, 78)


def applause(spider):
    """Quick alternating front-leg taps (clap-like)."""
    stand = [
        [[45, 45, -50], [45, 0, -50], [45, 0, -50], [45, 45, -50]],
    ]
    tap_rf = [
        [[50, 42, -58], [45, 0, -52], [45, 0, -52], [45, 45, -44]],
        [[45, 45, -50], [45, 0, -50], [45, 0, -50], [45, 45, -50]],
    ]
    tap_lf = [
        [[45, 45, -50], [50, 6, -58], [45, 0, -52], [45, 45, -44]],
        [[45, 45, -50], [45, 0, -50], [45, 0, -50], [45, 45, -50]],
    ]
    for coord in stand:
        spider.do_step(coord, 80)
    for _ in range(3):
        for coord in tap_rf:
            spider.do_step(coord, 88)
        for coord in tap_lf:
            spider.do_step(coord, 88)
    for coord in stand:
        spider.do_step(coord, 78)


def stretch(spider):
    """Slow reach up, then a held low “yawn” pose, then stand."""
    look_up(spider)
    sleep(0.35)
    look_down(spider)
    yawn_hold = [
        [[45, 45, -26], [45, 0, -42], [45, 0, -72], [45, 45, -80]],
    ]
    for coord in yawn_hold:
        spider.do_step(coord, max(55, gesture_speed() - 10))
    sleep(0.55)
    stand(spider)


def side_step(spider):
    """Small lateral weight shift (left bias, then right, then center)."""
    stand = [
        [[45, 45, -50], [45, 0, -50], [45, 0, -50], [45, 45, -50]],
    ]
    nudge_l = [
        [[40, 12, -52], [48, 38, -52], [48, 38, -52], [40, 12, -52]],
    ]
    nudge_r = [
        [[48, 38, -52], [40, 12, -52], [40, 12, -52], [48, 38, -52]],
    ]
    for coord in stand:
        spider.do_step(coord, 75)
    for coord in nudge_l:
        spider.do_step(coord, 78)
    sleep(0.12)
    for coord in nudge_r:
        spider.do_step(coord, 78)
    sleep(0.12)
    for coord in stand:
        spider.do_step(coord, 76)


def military_salute(spider):
    """
    Salute: lift **left front** leg (Picrawler leg order is
    [right front, left front, left rear, right rear]), hold pose ~2s, short bow, stand.
    Hold length: KAMOUN_SALUTE_HOLD_SEC (default 2 seconds).
    """
    try:
        hold_sec = float((os.environ.get("KAMOUN_SALUTE_HOLD_SEC", "2") or "2").strip() or 2.0)
    except ValueError:
        hold_sec = 2.0
    hold_sec = max(0.5, min(20.0, hold_sec))

    stand = [
        [[45, 45, -50], [45, 0, -50], [45, 0, -50], [45, 45, -50]],
    ]
    # Left front = index 1. Lift with high Z / arm-style pose (same family as wave_hand).
    left_front_up = [
        [[45, 45, -68], [52, 44, 122], [45, 0, -60], [45, 45, -34]],
    ]
    bow = [
        [[45, 45, -74], [45, 0, -58], [45, 0, -48], [45, 45, -64]],
    ]
    return_stand = [
        [[45, 45, -50], [45, 0, -50], [45, 0, -50], [45, 45, -50]],
    ]
    for coord in stand:
        spider.do_step(coord, 75)
    sleep(0.05)
    for coord in left_front_up:
        spider.do_step(coord, 85)
    sleep(hold_sec)
    for coord in bow:
        spider.do_step(coord, 68)
    sleep(0.12)
    for coord in return_stand:
        spider.do_step(coord, 78)
    sleep(0.05)


actions_dict = {
    "sit": sit,
    "stand": stand,
    "turn_left": turn_left,
    "turn_right": turn_right,
    "wave_hand": wave_hand,
    "wave_right": wave_right,
    "double_wave": double_wave,
    "beckon": beckon,
    "shake_hand": shake_hand,
    "fighting": fighting,
    "excited": excited,
    "play_dead": play_dead,
    "nod": nod,
    "shake_head": shake_head,
    "look_left": look_left,
    "look_right": look_right,
    "look_up": look_up,
    "look_down": look_down,
    "warm_up": warm_up,
    "push_up": push_up,
    "move": move,
    "back": back,
    "dance": dance,
    "bow": bow,
    "curtsy": curtsy,
    "celebrate": celebrate,
    "victory": celebrate,
    "victory_pose": celebrate,
    "peekaboo": peekaboo,
    "applause": applause,
    "stretch": stretch,
    "side_step": side_step,
    "military_salute": military_salute,
    "salute": military_salute,
    "handwork": handwork,
    "twist": twist,
    "swimming": swimming,
}


# Optional: map logical names → paths via ``kamoun_sound_paths.sound_effect_file("file.wav")``.
sounds_dict = {}

if __name__ == "__main__":
    from picrawler import Picrawler

    my_spider = Picrawler()

    actions = list(actions_dict.keys())
    for i, key in enumerate(actions_dict):
        print(f'{i} {key}')

    last_key = None

    try:
        while True:
            key = input()

            if key == '':
                print(actions[last_key])
                actions_dict[actions[last_key]](my_spider)
            else:
                key = int(key)
                if key > (len(actions) - 1):
                    print("Invalid key")
                else:
                    last_key = key
                    print(actions[key])
                    actions_dict[actions[key]](my_spider)

            # sleep(2)
            # wave_hand(my_spider)
            # shake_hand(my_spider)
            # fighting(my_spider)
            # excited(my_spider)
            # play_dead(my_spider)
            # nod(my_spider)
            # shake_head(my_spider)
            # look_left(my_spider)
            # look_right(my_spider)
            # look_up(my_spider)
            # look_down(my_spider)
            # warm_up(my_spider)
            # push_up(my_spider)

    except KeyboardInterrupt:
        pass
    except Exception as e:
        print(f'Error:\n {e}')
    finally:
        my_spider.do_action("sit", speed=pose_speed())
        sleep(.1)




