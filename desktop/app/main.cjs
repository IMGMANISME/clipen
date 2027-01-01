// Where the Clipen desktop app starts: its window (window.cjs). Started by Clipen itself with `--clipen-paint`, it opens
// no window and only draws one of the AI's paintings; by `--clipen-film`, the layers of a film.
require('./trial.cjs').shutDoors(process.env, require('electron').app.commandLine)
if (process.argv.includes('--clipen-paint')) require('./paint.cjs')
else if (process.argv.includes('--clipen-film')) require('./film-page.cjs')
else require('./window.cjs')
