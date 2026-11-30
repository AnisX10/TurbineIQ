"""Plant simulator: the stand-in for the physical 6B.03.

It holds the hidden degradation truth, evolves it with operating hours,
responds to commands, and publishes only sensor readings. Nothing in the
twin may import the truth from here.
"""
