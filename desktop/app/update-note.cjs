// What a release says about its Windows installer, signed with Clipen's own key: which version it is, for which system, how
// long the file is and its SHA-256. GitHub shows a SHA-256 too, but whoever got into the account could change both. This note
// they could not make. It has nothing to do with a Windows certificate, so an installer that has none, has one, or has another
// than before is all the same to it.
//
// The note is a text, and the signature is over that very text; scripts/update-key.mjs makes both.
const crypto = require('node:crypto')

/** Beside the installer in the release: { note, signature }. */
const NOTE = { win32: 'Clipen-app-Windows.json' }
const FOR = 'Clipen app update'
const systemOf = (platform) => ({ win32: 'win32-x64' }[platform])

const publicKey = (line) => crypto.createPublicKey({ key: { kty: 'OKP', crv: 'Ed25519', x: line }, format: 'jwk' })
const isKey = (line) => /^[A-Za-z0-9_-]{43}$/.test(line)

/** Something is wrong with the release itself: the file is then not one to hand to anybody. */
class Wrong extends Error {}

/** { version, size, sha256 } of a note signed with one of `keys`, for this system and for the version it was found under;
 *  otherwise `Wrong`. */
function readNote(text, { version, platform, keys }) {
  let note, signature
  try { ({ note, signature } = JSON.parse(text)) } catch { throw new Wrong('its note cannot be read') }
  if (typeof note !== 'string' || typeof signature !== 'string') throw new Wrong('its note cannot be read')
  const signed = Buffer.from(signature, 'base64')
  if (!keys.some((key) => isKey(key) && crypto.verify(null, Buffer.from(note, 'utf8'), publicKey(key), signed))) throw new Wrong('its note is not signed with a key this app knows')
  const said = JSON.parse(note)
  if (said.for !== FOR || said.format !== 1) throw new Wrong('its note is of a kind this version does not know')
  if (said.system !== systemOf(platform)) throw new Wrong(`its note is for ${said.system}`)
  // An older note put under a new number, or the other way round.
  if (said.version !== version) throw new Wrong(`its note is for version ${said.version}`)
  if (!Number.isInteger(said.size) || said.size <= 0 || !/^[0-9a-f]{64}$/.test(said.sha256)) throw new Wrong('its note does not say which file it is for')
  return { version, size: said.size, sha256: said.sha256 }
}

module.exports = { NOTE, FOR, Wrong, isKey, readNote, systemOf }
