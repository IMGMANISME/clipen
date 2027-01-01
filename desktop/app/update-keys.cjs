// The public halves of Clipen's own update keys: what a new version is checked with before Clipen on Windows replaces itself.
// Two of them, the one releases are signed with and a spare, so that losing either leaves a way to go on. Each is the
// 43-character line that `node scripts/update-key.mjs new` prints. The private halves are never here, in the repository or in
// any build: only the person who releases Clipen has them.
//
// Empty: not filled in yet. Everything is then as it was before there were keys (selfupdate.cjs).
module.exports = [
  // the key releases are signed with
  // the spare
]
