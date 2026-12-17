CLASS_NAME_RULE = "Class names can only contain letters, numbers, spaces, hyphens, and underscores."


def is_valid_class_name(name: str) -> bool:
    """Whether a name may be typed in. Names from existing files can be anything."""
    return bool(name.strip()) and all(c.isalnum() or c in " -_" for c in name)
