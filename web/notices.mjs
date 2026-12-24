// Include the licenses that accompany the exact installed frontend packages.
import { readFileSync, writeFileSync } from 'node:fs'

const read = path => readFileSync(path, 'utf8')
const { packages } = JSON.parse(read('package-lock.json'))
const sections = ['AgentLens\n' + read('../LICENSE')]
for (const [dir, entry] of Object.entries(packages)) {
  // Vite also injects a module preload helper into browser builds.
  if (!dir || (entry.dev && dir !== 'node_modules/vite')) continue
  const pkg = JSON.parse(read(dir + '/package.json'))
  if (entry.version !== pkg.version || !entry.integrity || !entry.resolved) {
    throw new Error('Unverified frontend package ' + dir)
  }
  const license = read(dir + (pkg.name === 'vite' ? '/LICENSE.md' : '/LICENSE'))
  sections.push([pkg.name + ' ' + pkg.version + ' (' + entry.license + ')',
    entry.resolved, entry.integrity, license].join('\n'))
}
writeFileSync('../agentlens/static/assets/licenses.txt', sections.join('\n\n'))
