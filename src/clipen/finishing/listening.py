"""Where something that hears music would be asked how near a track sounds to a description.

Nothing listens yet: tracks are chosen by what their catalogue says and what Clipen measures. A model that
hears music plugs in here and nowhere else. Clipen's list of local models says which model does the job, so
changing the model changes nothing in this file, the search or the Skill.

A listener has a ``name`` and ``near(path, words)``: how near the sound is to the words, higher is nearer,
or None when it cannot tell. The words stay on this computer; a listener never sends them anywhere."""


def listener():
    """What listens on this computer, or None."""
    return None


def nearest_first(found, words, ears):
    """The tracks as (path, track), nearest to the words first; each track keeps what was heard and by what."""
    heard = []
    for path, track in found:
        near = ears.near(path, words)
        if near is not None:
            track["heard"] = {"near": round(float(near), 4), "words": words, "by": ears.name}
        heard.append((path, track))
    # A track nothing could be told of goes last, and the catalogue's order stands between equals.
    return sorted(heard, key=lambda pair: -pair[1].get("heard", {}).get("near", float("-inf")))
