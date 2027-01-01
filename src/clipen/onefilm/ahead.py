"""What takes long is done while the AI goes on: what is marked in a film it has set down is found, and then its shots are
made at their full size, one after another. Nobody waits for it, and it stands back for what somebody waits for. When the
film changes it goes on with the film as it is then: shots that stayed the same are there already."""

from __future__ import annotations

import threading
import time

from . import elements, plainly


class Ahead:
    def __init__(self, job, say=lambda row: None):
        """say: told of every shot of a change that is there at its full size, so that it can be seen before the film is made."""
        self.say, self.told = say, {}
        self.job, self.over, self.text, self.turn, self.thread = job, threading.Event(), None, threading.Condition(), None
        self.new = False

    def start(self, text, new=False):
        """new: the film is only just set down, and nobody has looked at it yet."""
        with self.turn:
            self.text, self.new = text, new
            if self.thread is None:
                self.thread = threading.Thread(target=self._work, daemon=True)
                self.thread.start()
            self.turn.notify_all()

    def stop(self):
        self.over.set()
        with self.turn:
            self.turn.notify_all()
        if self.thread is not None:
            self.thread.join(30)
        self.over, self.text, self.thread = threading.Event(), None, None

    def _work(self):
        done, over = None, self.over
        while not over.is_set():
            with self.turn:
                while self.text == done and not over.is_set():
                    self.turn.wait()
                text = self.text
            if not over.is_set():
                self._one(text, over)
                done = text

    def _teller(self, film):
        """In a change: says which of the shots that became different are there, each once."""
        if not self.job.said.get("change") or not (was := self.job.read("before.html")):
            return None
        old, new = plainly.alike(elements.read(was)), plainly.alike(film)

        def there(n, path):
            name = film.shots[n].name
            if old.get(name) != new[name] and self.told.get(name) != path.name:
                self.told[name] = path.name
                self.say({"is": "made", "shot": name, "piece": path.name, "seconds": round(film.shots[n].seconds, 3)})

        return there

    def _one(self, text, over):
        began, told = time.monotonic(), ""
        # The shot being made is made to its end; what comes after it is of the newest film.
        newer = lambda: over.is_set() or self.text != text
        try:
            maker = self.job.maker(over)
            maker.beside = True
            film = maker.read(text)
            # A shot that is only cut so far mostly gets something drawn over it next, and would be made for nothing.
            bare = [n for n, s in enumerate(film.shots) if self.new and not s.layers and not s.join]
            made, there, wrong = maker.one_by_one(film, newer, bare, self._teller(film))
            told = "; ".join([f"{made} shots made, {there} of {len(film.shots)} there", *wrong])[:600]
        except Exception as error:  # noqa: BLE001 - whoever wants it next is told what is wrong
            told += "" if over.is_set() else f" {error!r}"[:300]
        with open(self.job.folder / "ahead.txt", "a", encoding="utf-8") as log:
            log.write(f"{time.monotonic() - began:.0f} s: {told or 'called off'}\n")
