// Optional local mount of the existing exact-original Linear comment sender.
// No provider inference or generic network transport is enabled by this mount.
import { lstatSync, readFileSync, realpathSync } from 'node:fs';
import { join, isAbsolute } from 'node:path';

export function localLinearBound(value) {
  return value !== null && typeof value === 'object' && !Array.isArray(value) &&
    Object.keys(value).sort().join(',') === 'linear_credential,schema' &&
    value.schema === 'uif.foo-local-linear-comment-binding/1' &&
    typeof value.linear_credential === 'string' &&
    /^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$/.test(value.linear_credential);
}

export function bindLocalLinear(value, { credentialDirectory = process.env.CREDENTIALS_DIRECTORY,
  read = readFileSync, metadata = lstatSync, canonical = realpathSync, send = fetch } = {}) {
  if (value === undefined) return { provider: async () => { throw Error('physical_egress_unbound'); } };
  if (!localLinearBound(value) || typeof credentialDirectory !== 'string' ||
      !isAbsolute(credentialDirectory) || canonical(credentialDirectory) !== credentialDirectory)
    throw Error('local_linear_binding_unverified');
  const path = join(credentialDirectory, value.linear_credential);
  const info = metadata(path);
  if (!info.isFile() || info.uid !== 0 || info.nlink !== 1 || info.mode & 0o077 ||
      info.size <= 0 || info.size > 8192 || canonical(path) !== path)
    throw Error('local_linear_credential_custody');
  const raw = read(path);
  const authorization = raw.toString('utf8').replace(/\n$/, '');
  if (raw.length !== info.size || !/^(?:Bearer )?[!-~]+$/.test(authorization))
    throw Error('local_linear_credential_invalid');
  return {
    linearAuthorization: authorization,
    provider: async (request) => {
      if (!(request instanceof Request) || request.url !== 'https://api.linear.app/graphql' ||
          request.method !== 'POST' || request.redirect !== 'manual' ||
          request.headers.get('authorization') !== authorization)
        throw Error('physical_egress_unbound');
      return send(request);
    },
  };
}
