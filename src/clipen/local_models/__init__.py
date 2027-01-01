"""The models Clipen runs on this computer, by the work they do rather than by which model does it.

A *job* is a kind of work the editing code asks for: hearing speech, timing words, cutting something out. Which model
does it is an entry in catalog.json: where it comes from, its pinned revision, every file with its size and SHA-256,
its licence and the packages that run it. Models of one *family* are run by the same worker, so the next generation of
a family is a new entry and nothing else; another kind of model needs a worker of its own, named in catalog.JOBS.

- catalog: the list, read and checked.
- choice: which entry this computer uses, which one it can go back to, and what is cleared away.
- compare: the short fixed samples a new model is tried on beside the one in use.
- upgrade: fetch a newer entry beside the one in use, check it, compare it, and only then change over.

catalog and choice use the standard library only: they are read before Clipen's packages are known to be whole."""
