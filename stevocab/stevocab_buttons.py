#
# PyTrain: a library for controlling Lionel Legacy engines, trains, switches, and accessories.
#
# Copyright (c) 2024-2026 Dave Swindell <pytraininfo.gmail.com>
#
# SPDX-FileCopyrightText: 2024-2026 Dave Swindell <pytraininfo.gmail.com>
# SPDX-License-Identifier: LGPL-3.0-only
#
import logging
from pytrain import *
from threading import Thread
from time import sleep

#
# StevoCab controls
#

def stevocab_thread(engine_gui, logger):
    from gpiozero import RotaryEncoder, Button

    import board
    import busio

    from adafruit_ads1x15.ads1115 import ADS1115
    from adafruit_ads1x15.analog_in import AnalogIn

    #
    # EC11 Rotary Encoder
    #

    speed = 0

    encoder = RotaryEncoder(
        17,
        27,
        wrap=False,
        threshold_steps=(0, 1)
    )

    dir_btn = Button(
        22,
        pull_up=True,
        bounce_time=0.1
    )

    #
    # HALT Button
    #

    halt_btn = Button(
        23,
        pull_up=True,
        bounce_time=0.1
    )

    #
    # Thumbstick Buttons
    #

    thumb1_btn = Button(
        24,
        pull_up=True,
        bounce_time=0.1,
        hold_time=1.0
    )

    thumb2_btn = Button(
        25,
        hold_time=1.0
    )

    #
    # ADS1115
    #

    i2c = busio.I2C(board.SCL, board.SDA)

    ads = ADS1115(i2c)

    thumb1_x = AnalogIn(ads, 0)
    thumb1_y = AnalogIn(ads, 1)

    thumb2_x = AnalogIn(ads, 2)
    thumb2_y = AnalogIn(ads, 3)

    #
    # Rotary callbacks
    #

    def speed_changed():
        from pytrain import CommandReq, TMCC2EngineCommandEnum
        nonlocal speed

        val = encoder.value

        if val > 0:
            speed = min(199, speed + 1)

        elif val < 0:
            speed = max(0, speed - 1)

        else:
            return

        encoder.steps = 0

        tmcc_id = engine_gui.scope_tmcc_id(CommandScope.ENGINE)
        if tmcc_id > 0:
            print(f"SPEED={speed} TMCC_ID={tmcc_id}")
            CommandReq(TMCC2EngineCommandEnum.ABSOLUTE_SPEED, tmcc_id, speed).send()

    def toggle_direction():
        from pytrain import CommandReq, TMCC2EngineCommandEnum
        nonlocal speed

        speed = 0

        tmcc_id = engine_gui.scope_tmcc_id(CommandScope.ENGINE)
        if tmcc_id > 0:
            print(f"TOGGLE_DIR TMCC_ID={tmcc_id}")
            CommandReq(TMCC2EngineCommandEnum.ABSOLUTE_SPEED, tmcc_id, 0).send()
            CommandReq(TMCC2EngineCommandEnum.TOGGLE_DIRECTION, tmcc_id).send()

    def halt():
        from pytrain import CommandReq, TMCC1HaltCommandEnum
        print("HALT")
        CommandReq(TMCC1HaltCommandEnum.HALT).send()

    def maybe_shutdown():

        if thumb1_btn.is_held and thumb2_btn.is_held:
            print("SHUTDOWN")

            subprocess.run(
                ["sudo", "shutdown", "-h", "now"],
                check=False
            )

    def stop_train():
        from pytrain import CommandReq, TMCC2EngineCommandEnum
        nonlocal speed

        #
        # Ignore if both thumbs are pressed;
        # shutdown logic owns that gesture.
        #
        if thumb2_btn.is_pressed:
            return

        tmcc_id = engine_gui.scope_tmcc_id(CommandScope.ENGINE)
        if tmcc_id > 0:
            speed = 0
            print(f"STOP TMCC_ID={tmcc_id}")
            CommandReq(TMCC2EngineCommandEnum.ABSOLUTE_SPEED, tmcc_id, speed).send()

    from threading import Thread
    from time import sleep

    crossing_active = False

    def send_quill(quill, tmcc_id):
        from pytrain import CommandReq, TMCC2EngineCommandEnum

        print(f"QUILLING_HORN={quill} TMCC_ID={tmcc_id}")
        CommandReq(TMCC2EngineCommandEnum.QUILLING_HORN, tmcc_id, quill).send()

    def crossing_whistle(engine_gui, logging):
        from pytrain import TMCC2EngineCommandEnum
        nonlocal crossing_active

        #
        # Ignore if both thumbs are pressed;
        # shutdown logic owns that gesture.
        #
        if thumb1_btn.is_pressed:
            return

        if crossing_active:
            return

        tmcc_id = engine_gui.scope_tmcc_id(CommandScope.ENGINE)
        if tmcc_id == 0:
            return

        crossing_active = True

        try:

            #
            # LONG
            #
            send_quill(15, tmcc_id)
            sleep(1.10)

            #
            # LONG
            #
            send_quill(15, tmcc_id)
            sleep(1.10)

            #
            # SHORT
            #
            send_quill(8, tmcc_id)
            sleep(0.35)

            #
            # LONG
            #
            send_quill(15, tmcc_id)
            sleep(1.10)

            send_quill(0, tmcc_id)

        finally:
            crossing_active = False


    from time import monotonic

    bell_on = False

    bell_active = False
    bell_press_time = None

    def process_bell(t2x, tmcc_id):

        nonlocal bell_on
        nonlocal bell_active
        nonlocal bell_press_time

        if t2x < STICK_CENTER:
            return

        #
        # Active whenever stick is right of center.
        #
        active = (t2x > STICK_CENTER)

        #
        # Rising edge
        #
        if active and not bell_active:

            bell_active = True
            bell_press_time = monotonic()
            return

        #
        # Falling edge (back to center)
        #
        if not active and bell_active:

            bell_active = False

            duration = monotonic() - bell_press_time
            bell_press_time = None

            #
            # Short push => Ding
            #
            if duration < 1.0:

                print(f"BELL_DING TMCC_ID={tmcc_id}")
                CommandReq(TMCC2EngineCommandEnum.RING_BELL, tmcc_id).send()

            #
            # Long push => Toggle Bell
            #
            else:

                bell_on = not bell_on

                if bell_on:

                    print(f"BELL_ON TMCC_ID={tmcc_id}")
                    CommandReq(TMCC2EngineCommandEnum.BELL_ON, tmcc_id).send()

                else:

                    print(f"BELL_OFF TMCC_ID={tmcc_id}")
                    CommandReq(TMCC2EngineCommandEnum.BELL_OFF, tmcc_id).send()


    last_quill = -1

    def process_quilling(t2x, tmcc_id):
        from pytrain import CommandReq, TMCC2EngineCommandEnum
        nonlocal last_quill
        nonlocal crossing_active

        QUILL_MAP = [
            (12000, 1),
            (11000, 2),
            (10000, 3),
            ( 9000, 4),
            ( 8000, 5),
            ( 7000, 6),
            ( 6000, 7),
            ( 5000, 8),
            ( 4000, 9),
            ( 3000,10),
            ( 2500,11),
            ( 2000,12),
            ( 1500,13),
            ( 1000,14),
            (    0,15),
        ]

        if t2x > STICK_CENTER:
            return

        if crossing_active:
            return

        if t2x == STICK_CENTER:
            quill = 0
        else:
            quill = 15
            for threshold, q in QUILL_MAP:
                if t2x >= threshold:
                    quill = q
                    break

        #
        # Only send when changed
        #
        if quill > 0 & quill != last_quill:

            send_quill(quill, tmcc_id)

        last_quill = quill

    last_coupler_zone = 0

    REAR_COUPLER_THRESHOLD = 6000
    FRONT_COUPLER_THRESHOLD = 20000

    def process_coupler(t2y, tmcc_id):
        nonlocal last_coupler_zone
        from pytrain import CommandReq, TMCC2EngineCommandEnum

        #
        # Zones:
        #
        # -1 = REAR (left of center)
        #  0 = CENTER
        #  1 = FRONT (right of center)
        #

        if t2y <= REAR_COUPLER_THRESHOLD:
            zone = -1

        elif t2y >= FRONT_COUPLER_THRESHOLD:
            zone = 1

        else:
            zone = 0

        #
        # Fire only when entering the zone
        #

        if zone != last_coupler_zone:

            if zone == -1:

                print(f"REAR_COUPLER TMCC_ID={tmcc_id}")
                CommandReq(TMCC2EngineCommandEnum.REAR_COUPLER, tmcc_id).send()

            elif zone == 1:

                print(f"FRONT_COUPLER TMCC_ID={tmcc_id}")
                CommandReq(TMCC2EngineCommandEnum.FRONT_COUPLER, tmcc_id).send()

        last_coupler_zone = zone

    boost_active = False
    brake_active = False

    last_boost_send = 0
    last_brake_send = 0

    BOOST_PERIOD = 0.30
    BOOST_THRESHOLD = 20000
    BRAKE_THRESHOLD = 6000

    def process_boost_brake(t1x, tmcc_id):
        nonlocal boost_active
        nonlocal brake_active

        boost_active = False
        brake_active = False

        if t1x >= BOOST_THRESHOLD:
            boost_active = True

        elif t1x <= BRAKE_THRESHOLD:
            brake_active = True

    STICK_CENTER = 13000
    STICK_DEADBAND = 500
    AXIS_RATIO = 1.5

    def normalize_stick(x, y):

        dx = abs(x - STICK_CENTER)
        dy = abs(y - STICK_CENTER)

        #
        # Apply deadband
        #

        if dx <= STICK_DEADBAND:
            x = STICK_CENTER
            dx = 0

        if dy <= STICK_DEADBAND:
            y = STICK_CENTER
            dy = 0

        #
        # Axis dominance
        #

        if dx > (dy * AXIS_RATIO):
            #
            # X wins
            #
            y = STICK_CENTER

        elif dy > (dx * AXIS_RATIO):
            #
            # Y wins
            #
            x = STICK_CENTER

        else:
            #
            # Diagonal / ambiguous
            #
            x = STICK_CENTER
            y = STICK_CENTER

        return x, y

    #
    # Wire callbacks
    #

    encoder.when_rotated = speed_changed

    dir_btn.when_pressed = toggle_direction

    halt_btn.when_pressed = halt

    print("StevoCab controls initialized")

    thumb1_btn.when_held = maybe_shutdown
    thumb1_btn.when_pressed = stop_train

    thumb2_btn.when_held = maybe_shutdown
    thumb2_btn.when_pressed = lambda: Thread(
        target=crossing_whistle,
        args=(engine_gui,logger,),
        daemon=True
    ).start()

    last_t1x, last_t1y = normalize_stick(thumb1_x.value, thumb1_y.value)
    last_t2x, last_t2y = normalize_stick(thumb2_x.value, thumb2_y.value)

    #
    # Thumbstick polling loop
    #

    while True:
        from pytrain import CommandReq, TMCC2EngineCommandEnum

        tmcc_id = engine_gui.scope_tmcc_id(CommandScope.ENGINE)
        if tmcc_id > 0:
            t1x, t1y = normalize_stick(thumb1_x.value, thumb1_y.value)
            t2x, t2y = normalize_stick(thumb2_x.value, thumb2_y.value)

            process_quilling(t2x, tmcc_id)
            process_bell(t2x, tmcc_id)
            process_coupler(t2y, tmcc_id)
            process_boost_brake(t1x, tmcc_id)

            now = monotonic()

            if boost_active and now - last_boost_send > BOOST_PERIOD:

                print(f"BOOST_SPEED TMCC_ID={tmcc_id}")
                CommandReq(TMCC2EngineCommandEnum.BOOST_SPEED, tmcc_id).send()
                last_boost_send = now

            if brake_active and now - last_brake_send > BOOST_PERIOD:

                print(f"BRAKE_SPEED TMCC_ID={tmcc_id}")
                CommandReq(TMCC2EngineCommandEnum.BRAKE_SPEED, tmcc_id).send()
                last_brake_send = now

            last_t1x = t1x
            last_t1y = t1y

            last_t2x = t2x
            last_t2y = t2y

        sleep(0.05)

#
# Existing code
#
logger = logging.getLogger(__name__)

#
# LSW - added width, height, and correct scale_factor to work on the StevoCab screen
#
engine_gui = EngineGui(scope=CommandScope.ENGINE, tmcc_id=None, scale_by=0.8, width=400, height=800, num_recents=5)

#
# Start StevoCab thread
#

Thread(
    target=stevocab_thread,
    args=(engine_gui,logger,),
    daemon=True,
    name="StevoCab"
).start()
