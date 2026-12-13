"""What a designed effect must hold up to, frame by frame.

The designer reads its own frame sheets against these questions before moving on; the final turn
looks at the rendered film with the same eyes.
"""

EFFECT_QUESTIONS = (
    "does every in-between frame hold up, with edges on the real outline and moving with it",
    "does whatever should sit on a moving object or a moving camera (words, light, a frame, a "
    "magnifier) stay on it in every frame, without sliding off or floating",
    "is there a ghost, a doubled object, a black or empty strip, a floating cut-out piece or a "
    "sudden jump to full frame",
    "does text sit inside the real scene, behind people and moving things, and clear of faces and hands",
    "does it look stitched into the footage or laid on top, such as a drawn frame, a ringed label "
    "or a flat colour panel",
    "can a viewer see what changes at normal speed, or is it too faint or too quick to read",
    "is every word crisp at its edges, or softened by a blur, a wide glow or a heavy shadow",
)
EFFECT_CHECKLIST = "; ".join(f"({n}) {question}" for n, question in enumerate(EFFECT_QUESTIONS, 1))
