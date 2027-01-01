// D1 on this computer: the few calls the relay makes of it, over Node's own SQLite.
import { DatabaseSync } from 'node:sqlite'
import { readFileSync } from 'node:fs'

export const schema = readFileSync(new URL('../schema.sql', import.meta.url), 'utf8')

export function d1(file = ':memory:') {
  const db = new DatabaseSync(file)
  db.exec(schema)
  const prepare = (sql) => {
    const statement = (values) => ({
      bind: (...given) => statement(given),
      run: async () => ({ meta: { changes: Number(db.prepare(sql).run(...values).changes) } }),
      all: async () => ({ results: db.prepare(sql).all(...values) }),
    })
    return statement([])
  }
  return {
    db,
    prepare,
    async batch(statements) {
      const done = []
      db.exec('BEGIN')
      try {
        for (const one of statements) done.push(await one.run())
        db.exec('COMMIT')
      } catch (error) {
        db.exec('ROLLBACK')
        throw error
      }
      return done
    },
  }
}
