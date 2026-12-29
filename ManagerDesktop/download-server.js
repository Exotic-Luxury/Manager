// download-server.js - Downloads the ManagerServer backend from the latest GitHub release
const fs = require('fs');
const { createHash } = require('node:crypto');
const { Readable, Transform } = require('node:stream');
const { pipeline } = require('node:stream/promises');
const path = require('path');
const { spawnSync } = require('child_process');

const RUNTIMES = ['win-x64', 'win-arm64', 'osx-x64', 'osx-arm64', 'linux-x64', 'linux-arm64'];
const PLATFORMS = { win32: 'win', darwin: 'osx', linux: 'linux' };

// Runtime can be passed explicitly (e.g. `npm run download-server -- osx-x64`
// for cross-builds in CI), otherwise it's detected from the current machine.
const runtime = process.argv[2] || `${PLATFORMS[process.platform]}-${process.arch}`;

const ext = runtime.startsWith('linux-') ? 'tar.gz' : 'zip';
const asset = `ManagerServer-${runtime}.${ext}`;
const releases = 'https://api.github.com/repos/Manager-io/Manager/releases/latest';
const targetDir = path.join(__dirname, 'ManagerServer');
async function download(archivePath) {
  const metadata = await fetch(releases, { redirect: 'error', signal: AbortSignal.timeout(15000) });
  if (!metadata.ok) throw new Error(`Release lookup failed: ${metadata.status}`);
  const release = await metadata.json();
  const file = release.assets.find(entry => entry.name === asset);
  if (!file || !/^sha256:[0-9a-f]{64}$/.test(file.digest) ||
      !Number.isSafeInteger(file.size) || file.size <= 0 || file.size > 256 * 1024 * 1024) {
    throw new Error('Missing or invalid ManagerServer release metadata');
  }
  const url = `https://github.com/Manager-io/Manager/releases/download/${encodeURIComponent(release.tag_name)}/${asset}`;
  const response = await fetch(url, { signal: AbortSignal.timeout(120000) });
  if (!response.ok || !response.body) throw new Error(`Download failed: ${response.status}`);
  const hash = createHash('sha256');
  let size = 0;
  const check = new Transform({
    transform(chunk, encoding, done) {
      size += chunk.length;
      if (size > file.size) return done(new Error('Unexpected download size'));
      hash.update(chunk);
      done(null, chunk);
    }
  });
  await pipeline(Readable.fromWeb(response.body), check, fs.createWriteStream(archivePath, { flags: 'wx' }));
  if (size !== file.size || `sha256:${hash.digest('hex')}` !== file.digest) {
    throw new Error('ManagerServer archive failed integrity verification');
  }
}

async function main() {
  if (!RUNTIMES.includes(runtime)) {
    throw new Error(`Unsupported runtime: ${runtime} (expected one of ${RUNTIMES.join(', ')})`);
  }

  const temp = fs.mkdtempSync(path.join(__dirname, '.manager-server-'));
  const archivePath = path.join(temp, asset);
  const extracted = path.join(temp, 'extracted');
  try {
    await download(archivePath);
    fs.mkdirSync(extracted);
    const result = spawnSync('tar', ['-xf', archivePath, '-C', extracted], { stdio: 'inherit' });
    if (result.status !== 0) throw new Error('Extraction failed');
    const binary = path.join(extracted, runtime.startsWith('win-') ? 'ManagerServer.exe' : 'ManagerServer');
    if (!fs.lstatSync(binary).isFile()) throw new Error('Invalid ManagerServer executable');
    if (!runtime.startsWith('win-')) fs.chmodSync(binary, 0o755);

    fs.rmSync(targetDir, { recursive: true, force: true });
    fs.renameSync(extracted, targetDir);
  } finally {
    fs.rmSync(temp, { recursive: true, force: true });
  }

  console.log(`ManagerServer extracted to ${targetDir}`);
}

main()
  .catch((err) => {
    console.error(err.message);
    process.exitCode = 1;
  });
