"""MatGen: generate PBR materials from a text prompt.

Importing this package must stay free of `bpy`, so the `generation` subpackage
can be tested without Blender. The Blender-facing modules are imported inside
register()/unregister().
"""


def _modules():
    from . import operators, panel, preferences, properties

    # Order matters: preferences and properties first, UI last.
    return (preferences, properties, operators, panel)


def register():
    for module in _modules():
        module.register()


def unregister():
    for module in reversed(_modules()):
        module.unregister()
