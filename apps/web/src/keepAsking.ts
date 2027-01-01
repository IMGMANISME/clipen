/** Asks again for as long as nothing answers, for what goes on by itself meanwhile: a moment without Clipen is not its failure. */
export async function keepAsking<T>(ask: () => Promise<T>, until = Date.now() + 5 * 60_000): Promise<T> {
  for (;;) {
    try { return await ask() } catch (error) {
      if ((error as { status?: unknown } | null)?.status !== 0 || Date.now() > until) throw error
      await new Promise((done) => setTimeout(done, 2000))
    }
  }
}
