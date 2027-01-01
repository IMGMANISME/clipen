"""What every file FFmpeg makes for Clipen is given besides its picture and sound: nothing.

FFmpeg copies what a file says about itself into the files made from it, unless told not to. Cameras say a lot: a
timecode, chapters, the place it was filmed. A timecode or a chapter comes out as a track of its own, neither picture
nor sound, in every shot and then in the film; the step that raised a finished film's sound could not carry such a
track, and threw away films that were done. The place would have gone out with the film the person shares.
"""

# After the inputs, before the output's name.
BARE = ("-map_metadata", "-1", "-map_chapters", "-1")
