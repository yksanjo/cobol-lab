"""Naive translation of ROUNDNEG.cbl."""
# COMPUTE ... ROUNDED becomes Python round(); no ROUNDED becomes int().
neg, pos, rate = -2.5, 2.5, 0.125
print(f"ROUNDED -2.5:  {round(neg):d}")
print(f"ROUNDED  2.5:  {round(pos):2d}")
print(f"ROUNDED 0.125: {round(rate, 2):.2f}")
print(f"PLAIN   -2.5:  {int(neg):d}")
