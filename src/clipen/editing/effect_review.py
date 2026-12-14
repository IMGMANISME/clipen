"""What a designed effect must hold up to, frame by frame.

The designer reads its own frame sheets against these questions before moving on; the final turn
looks at the rendered film with the same eyes.
"""

# Each question asks whether the effect does what it was designed to do. How the effects look,
# laid over the picture or worked into it, is the style's choice: the template's, or the person's.
EFFECT_QUESTIONS = (
    "does every in-between frame hold up; where an edge follows something real, does it stay on its outline",
    "does whatever is meant to sit on a moving object or a moving camera (words, light, a frame, a "
    "magnifier) stay on it in every frame, without sliding off",
    "is there a ghost, a doubled object, a black or empty strip, a broken cut-out piece or an "
    "unintended jump to full frame",
    "is text clear of faces and hands, and where it is meant to sit behind people or things, does it",
    "can a viewer see what changes at normal speed, or is it too faint or too quick to read",
    "is every word crisp at its edges, or softened by a blur, a wide glow or a heavy shadow",
)
EFFECT_CHECKLIST = "; ".join(f"({n}) {question}" for n, question in enumerate(EFFECT_QUESTIONS, 1))
