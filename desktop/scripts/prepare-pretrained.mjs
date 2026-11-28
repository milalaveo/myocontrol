import { createHash } from 'node:crypto'
import { mkdir, readFile, stat, writeFile, rename, rm } from 'node:fs/promises'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const desktop = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const root = path.resolve(desktop, '..')
const output = path.join(desktop, 'build/pretrained')
const args = process.argv.slice(2)
if (args.length && (args.length !== 2 || args[0] !== '--config'))
  throw new Error('Usage: node scripts/prepare-pretrained.mjs [--config local-config.json]')
const configPath = args[1] || process.env.MYOCONTROL_PRETRAINED_CONFIG
const configuration = configPath
  ? JSON.parse(await readFile(path.resolve(configPath), 'utf8'))
  : {
      format: 'myocontrol-pretrained-config-v1',
      models: [
        {
          id: 'local-db2-lda',
          name: 'DB2 participant 1 - pilot LDA',
          path: path.join(root, 'data/artifacts/db2-s1-lda-baseline/model.json'),
          optional: true,
          source_kind: 'dataset',
          description:
            'Existing five-gesture, four-channel DB2 pilot. Offline DB2 replay only; input units are unspecified.',
          scope:
            'Within-subject offline DB2 pilot; not a research source package and not validated for BITalino inference or cross-user performance.',
        },
      ],
    }
if (
  configuration.format !== 'myocontrol-pretrained-config-v1' ||
  !Array.isArray(configuration.models) ||
  configuration.models.length > 64
)
  throw new Error('Invalid pretrained build configuration')
await mkdir(output, { recursive: true })
const catalog = { format: 'myocontrol-pretrained-catalog-v1', models: [] }
const seen = new Set()
for (const entry of configuration.models) {
  if (
    !entry ||
    typeof entry.id !== 'string' ||
    !/^[a-z][a-z0-9-]{0,79}$/.test(entry.id) ||
    entry.id.startsWith('builtin-') ||
    entry.id === 'catalog' ||
    seen.has(entry.id)
  )
    throw new Error('Invalid or reserved pretrained model identity')
  seen.add(entry.id)
  for (const [key, limit] of [
    ['name', 255],
    ['description', 1000],
    ['scope', 1000],
  ])
    if (typeof entry[key] !== 'string' || entry[key].length < 1 || entry[key].length > limit)
      throw new Error(`Invalid pretrained ${key}`)
  if (
    !['dataset', 'synthetic', 'device'].includes(entry.source_kind) ||
    typeof entry.path !== 'string'
  )
    throw new Error('Invalid pretrained source')
  const source = path.resolve(
    configPath ? path.dirname(path.resolve(configPath)) : root,
    entry.path,
  )
  let info
  try {
    info = await stat(source)
  } catch (error) {
    if (error.code === 'ENOENT' && entry.optional === true) continue
    throw error
  }
  if (!info.isFile() || info.size > 8 * 1024 * 1024)
    throw new Error('Pretrained model must be JSON of at most 8 MiB')
  const payload = await readFile(source)
  const model = JSON.parse(payload.toString('utf8'))
  const config = model.feature_config
  const classes = model.classes
  if (
    !['lda', 'svm', 'mlp'].includes(model.family) ||
    !config ||
    ![2, 4].includes(config.channels) ||
    !Array.isArray(classes) ||
    classes.length < 2 ||
    classes.length > 50 ||
    !classes.includes('rest') ||
    new Set(classes).size !== classes.length
  )
    throw new Error('Invalid safe pretrained model contract')
  // Runtime performs the complete classifier schema validation before listing/use.
  function checkFinite(value) {
    if (typeof value === 'number' && !Number.isFinite(value))
      throw new Error('Pretrained parameters must be finite JSON numbers')
    if (Array.isArray(value)) value.forEach(checkFinite)
    else if (value && typeof value === 'object') Object.values(value).forEach(checkFinite)
  }
  checkFinite(model)
  const file = `${entry.id}.json`
  await writeFile(path.join(output, `${file}.tmp`), payload)
  await rename(path.join(output, `${file}.tmp`), path.join(output, file))
  catalog.models.push({
    id: entry.id,
    name: entry.name,
    file,
    sha256: createHash('sha256').update(payload).digest('hex'),
    source_kind: entry.source_kind,
    description: entry.description,
    scope: entry.scope,
  })
}
catalog.models.sort((left, right) => left.id.localeCompare(right.id, 'en'))
await writeFile(path.join(output, 'catalog.json.tmp'), `${JSON.stringify(catalog, null, 2)}\n`)
await rename(path.join(output, 'catalog.json.tmp'), path.join(output, 'catalog.json'))
// Remove only known generated model files left by a previous catalog, never directories.
const { readdir } = await import('node:fs/promises')
for (const name of await readdir(output))
  if (
    /^[a-z][a-z0-9-]{0,79}\.json$/.test(name) &&
    name !== 'catalog.json' &&
    !catalog.models.some((entry) => entry.file === name)
  )
    await rm(path.join(output, name))
console.log(
  `Prepared ${catalog.models.length} optional pretrained models; built-in LDA/SVM/MLP are supplied by the runtime.`,
)
