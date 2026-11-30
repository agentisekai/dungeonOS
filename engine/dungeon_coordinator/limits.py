"""Two bounds, each a setting. Absent: 256 and 256, exactly as before.

  "dungeon_room_limit": 256   how many rooms one saved dungeon may hold. The one standing dungeon (every
                              installed module as a level) needs thousands; a run never enters them all.
  "run_step_limit": 256       how many steps (rooms and level exits) one run may have: a draft, a compiled
                              level run, a queued job. A route through the dungeon is bound by this.

Both stay bounds against a runaway builder, not design limits.
"""
ROOMS = 256
STEPS = 256


def configure(config):
    global ROOMS, STEPS
    for key, name in (('dungeon_room_limit', 'ROOMS'), ('run_step_limit', 'STEPS')):
        value = (config or {}).get(key)
        if type(value) is int and 1 <= value <= 100000:
            globals()[name] = value


def rooms():
    return ROOMS


def steps():
    return STEPS
