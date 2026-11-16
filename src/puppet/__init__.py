"""Brain for the marionette animatronic: webcam in, serial commands out.

Where to start reading: __main__.py builds everything and runs the main loop.
Data flows one way through these modules:

    vision/camera.py     webcam or video file -> frames
    vision/pose.py       frames -> body landmarks (MediaPipe); picks which person is "the guest"
    vision/presence.py   is a guest standing there? -> guest_arrived / guest_left events
    vision/gestures.py   what is the guest doing? -> wave / arms_up / too_close events
    show/show.py         Ulric's state machine: events -> lines, motions and lights
    show/motion.py       keyframed motions -> channel positions over time
    show/audio.py        voice lines through the laptop speakers, and their loudness for the jaw
    show/mimic.py        mimic mode: the guest's arms -> Ulric's arms
    output/rig.py        channel positions (0..1) -> servo angles, sent only when they change
    output/protocol.py   the text commands the Arduino understands (e.g. "LARM:90")
    output/backends.py   where commands go: the real Arduino (serial) or a mock

Supporting modules:

    config.py            loads and checks every YAML file in config/ and content/
    events.py            the event names passed from vision to the show
    vision/overlay.py    the debug window
"""
