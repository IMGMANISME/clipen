// Whether this app is a test version, which its version number says: x.y.z-rc.N is one, x.y.z is what everybody gets. One packed
// to be tried as everybody will get it says so itself (build.mjs --as-release).
// src/clipen/trial.py is the same for the program inside, and tells the page. What only Clipen's makers need asks here.
const { told } = require('./update.cjs')
const { version, clipen, asRelease } = require('../package.json')

/** The whole number. What packs the app writes the systems' own form of it, without the trial, over `version` (build.mjs). */
const VERSION = clipen ?? version
const TRIAL = told(VERSION).trial !== null && !asRelease

/** What an app that is out is started with from outside and does not listen to: settings for Clipen's own tests and between its own
 *  parts, which it gives itself after this, and Chromium's door for a debugger. Node's own are shut in the program itself (build.mjs).
 *  First thing when the app starts, for each of its runs. */
function shutDoors(environment, commandLine, trial = TRIAL) {
  if (trial) return
  for (const name of Object.keys(environment)) if (/^CLIPEN_(?!LANG$)/i.test(name)) delete environment[name]
  for (const name of ['remote-debugging-port', 'remote-debugging-pipe', 'remote-debugging-address', 'remote-allow-origins', 'js-flags']) commandLine.removeSwitch(name)
}

module.exports = { TRIAL, VERSION, shutDoors }
