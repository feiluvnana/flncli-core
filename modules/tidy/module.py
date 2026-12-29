"""`flncli tidy`. The rules are in tidy.py of the core, because they also run when this module is off."""
import tidy


def command(args):
    print(tidy.report())
