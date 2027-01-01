"""One process that draws frames: reads what is wanted from its input, a line each, and answers with the pictures."""

import json
import os
import struct
import sys


def main():
    out = os.fdopen(os.dup(1), "wb")
    # Whatever a library prints must not end up between the pictures.
    os.dup2(2, 1)
    import cv2

    cv2.setNumThreads(1)
    from . import drawn
    from .engine import Film
    from .ways import Unclear

    films, last = {}, []
    for line in sys.stdin:
        asked = json.loads(line)
        try:
            path, scale = asked["film"], asked["scale"]
            film = films.get((path, scale))
            if film is None:
                with open(path, encoding="utf-8") as file:
                    told = json.load(file)
                drawn.fonts(told["fonts"])
                film = films[path, scale] = Film(told["film"], scale)
                last.append((path, scale))
                while len(last) > 2:
                    films.pop(last.pop(0), None)
            data, good = film.frame(asked["frame"]).tobytes(), 0
        except Unclear as error:
            data, good = str(error).encode(), 1
        except Exception as error:  # Said to whoever asked; this process goes on.
            import traceback

            traceback.print_exc()
            data, good = f"{type(error).__name__}: {error}".encode(), 2
        out.write(struct.pack("<BQ", good, len(data)))
        out.write(data)
        out.flush()


if __name__ == "__main__":
    main()
