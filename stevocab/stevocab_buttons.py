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

 
    # screen saver 
    from time import monotonic
    import subprocess

    screen_saver_enabled = False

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
        print(f"SPEED={speed} TMCC_ID={tmcc_id}")
        CommandReq(TMCC2EngineCommandEnum.ABSOLUTE_SPEED, tmcc_id, speed).send()

    def toggle_direction():
        from pytrain import CommandReq, TMCC2EngineCommandEnum
        nonlocal speed

        speed = 0

        tmcc_id = engine_gui.scope_tmcc_id(CommandScope.ENGINE)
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

    BELL_START = 15000
    BELL_TOGGLE = 22000
    last_bell_zone = 0
    bell_on = False

    def process_bell(t2x):
        from pytrain import CommandReq, TMCC2EngineCommandEnum
        nonlocal last_bell_zone
        nonlocal bell_on

        #
        # Zones:
        #
        # 0 = center
        # 1 = ding
        # 2 = toggle
        #

        if t2x < BELL_START:
            zone = 0

        elif t2x < BELL_TOGGLE:
            zone = 1

        else:
            zone = 2

        #
        # Generate event only when entering a zone
        #
        if zone != last_bell_zone:
            tmcc_id = engine_gui.scope_tmcc_id(CommandScope.ENGINE)
            print(f"ZONE={zone} TMCC_ID={tmcc_id}")


            #
            # Center -> Ding
            #
            if zone == 1:
                print("BELL DING")
                CommandReq(TMCC2EngineCommandEnum.RING_BELL, tmcc_id).send()

            #
            # Push all the way up
            #
            elif zone == 2:
                print("BELL TOGGLE")

                if not bell_on:
                    CommandReq(TMCC2EngineCommandEnum.BELL_ON, tmcc_id).send()
                    bell_on = True
                else:
                    CommandReq(TMCC2EngineCommandEnum.BELL_OFF, tmcc_id).send()
                    bell_on = False

            last_bell_zone = zone

    last_quill = -1

    def process_quilling(t2x):
        from pytrain import CommandReq, TMCC2EngineCommandEnum
        nonlocal last_quill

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

        if t2x >= STICK_CENTER:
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

            tmcc_id = engine_gui.scope_tmcc_id(CommandScope.ENGINE)
            print(f"QUILL={quill} TMCC_ID={tmcc_id}")
            CommandReq(TMCC2EngineCommandEnum.QUILLING_HORN, tmcc_id, quill).send()

        last_quill = quill

    last_coupler_zone = 0

    REAR_COUPLER_THRESHOLD = 6000
    FRONT_COUPLER_THRESHOLD = 20000

    def process_coupler(t2y):
        nonlocal last_coupler_zone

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

                print("REAR_COUPLER")

                # TODO:
                # cab.rear_coupler()

            elif zone == 1:

                print("FRONT_COUPLER")

                # TODO:
                # cab.front_coupler()

        last_coupler_zone = zone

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

    #
    # Thumbstick polling loop
    #

    thumb1_btn.when_held = maybe_shutdown
    thumb2_btn.when_held = maybe_shutdown

    last_t1x, last_t1y = normalize_stick(thumb1_x.value, thumb1_y.value)
    last_t2x, last_t2y = normalize_stick(thumb2_x.value, thumb2_y.value)

    while True:

        t1x, t1y = normalize_stick(thumb1_x.value, thumb1_y.value)
        t2x, t2y = normalize_stick(thumb2_x.value, thumb2_y.value)

        process_quilling(t2x)
        process_bell(t2x)
        process_coupler(t2y)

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
