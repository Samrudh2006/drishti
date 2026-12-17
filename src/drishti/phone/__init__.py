"""The phone: Drishti's screen in a phone browser, on your own network.

A person at the PC holds Ctrl+Alt+Space and talks. A person on the sofa holds a
phone. This package is the second of those: a small page served by the brain's
own machine, a pairing code the PC prints, and nothing else reachable from the
network until that code is answered.

It adds no second way to act. The page asks the session that is already running
for a task, through the brain's owner-only control channel, and the client the
person already has on the PC carries the lines out. So the phone inherits the
safety gate, the mode and the confirmations that were there before it.

    python -m drishti.phone            # prints the URL and the code

Nothing here is exposed to the internet, and no account or key is involved.
"""
