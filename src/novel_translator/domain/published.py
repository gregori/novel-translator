"""Parse chapters published on the novels-site."""

from novel_translator.domain.errors import ValidationError

_FENCE = "---"


def published_body(text: str) -> str:
    """Return the chapter body without the export front matter.

    Args:
        text: The published Markdown file, line endings already ``\\n``.

    Returns:
        The body with surrounding blank lines removed.

    Raises:
        ValidationError: The file does not open with a closed front matter.
    """
    lines = text.split("\n")
    if not lines or lines[0].strip() != _FENCE:
        raise ValidationError("The published file has no front matter.")
    for index, line in enumerate(lines[1:], start=1):
        if line.strip() == _FENCE:
            return "\n".join(lines[index + 1 :]).strip("\n")
    raise ValidationError("The published file front matter is not closed.")


def same_text(published: str, artifact: str) -> bool:
    """Tell whether a published body matches an artifact's content."""
    return published == artifact.strip("\n")
