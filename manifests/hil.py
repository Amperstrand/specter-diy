# The HIL image: the release image plus the test console.
# hil/ holds the console (test_mode.py) and the config that turns it on, so it
# exists in exactly the images built from this manifest, debug.py and unix.py.
include('../f469-disco/manifests/disco.py')
freeze('../src')
freeze('../boot/main')
freeze('../hil')
