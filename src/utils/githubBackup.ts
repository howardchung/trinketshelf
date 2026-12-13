import type { PersistedStore } from '../types';

export const DEFAULT_GITHUB_REPO = 'howardchung/data';
export const DEFAULT_GITHUB_FILE_PATH = 'trinketshelf.json';

const GITHUB_CONFIG_KEY = 'trinketshelf_github_sync_v1';
const GITHUB_META_KEY = 'trinketshelf_github_sync_meta_v1';

export interface GitHubSyncConfig {
  repo: string;
  filePath: string;
  token: string;
  autoBackup: boolean;
}

export interface GitHubSyncMeta {
  lastBackupAt?: string;
  lastRestoreAt?: string;
  lastSha?: string;
  lastRepo?: string;
  lastFilePath?: string;
  htmlUrl?: string;
}

export function utf8ToBase64(text: string): string {
  const bytes = new TextEncoder().encode(text);
  const chunkSize = 0x8000;
  let binary = '';
  for (let i = 0; i < bytes.length; i += chunkSize) {
    const chunk = bytes.subarray(i, i + chunkSize);
    binary += String.fromCharCode(...chunk);
  }
  return btoa(binary);
}

export function base64ToUtf8(base64: string): string {
  const cleaned = base64.replace(/\s+/g, '');
  const binary = atob(cleaned);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) {
    bytes[i] = binary.charCodeAt(i);
  }
  return new TextDecoder().decode(bytes);
}

export function normalizeGitHubRepo(
  raw: string
): { owner: string; repo: string; fullName: string } | null {
  const trimmed = raw.trim() || DEFAULT_GITHUB_REPO;
  const stripped = trimmed
    .replace(/^https?:\/\/github\.com\//i, '')
    .replace(/^github\.com\//i, '')
    .replace(/\.git$/i, '')
    .replace(/^\/+|\/+$/g, '');

  const parts = stripped.split('/');
  if (parts.length !== 2) return null;
  const [owner, repo] = parts;
  if (!owner || !repo || /\s/.test(owner) || /\s/.test(repo)) return null;
  return { owner, repo, fullName: `${owner}/${repo}` };
}

export function normalizeGitHubFilePath(raw: string): string {
  const cleaned = raw.trim().replace(/^\/+|\/+$/g, '');
  return cleaned || DEFAULT_GITHUB_FILE_PATH;
}

function encodeContentsPath(filePath: string): string {
  return filePath
    .split('/')
    .filter(Boolean)
    .map((segment) => encodeURIComponent(segment))
    .join('/');
}

export function loadGitHubSyncConfig(): GitHubSyncConfig {
  try {
    const raw = localStorage.getItem(GITHUB_CONFIG_KEY);
    if (!raw) {
      return {
        repo: DEFAULT_GITHUB_REPO,
        filePath: DEFAULT_GITHUB_FILE_PATH,
        token: '',
        autoBackup: true,
      };
    }
    const parsed = JSON.parse(raw) as Partial<GitHubSyncConfig>;
    return {
      repo: typeof parsed.repo === 'string' && parsed.repo.trim() ? parsed.repo : DEFAULT_GITHUB_REPO,
      filePath:
        typeof parsed.filePath === 'string' && parsed.filePath.trim()
          ? parsed.filePath
          : DEFAULT_GITHUB_FILE_PATH,
      token: typeof parsed.token === 'string' ? parsed.token : '',
      autoBackup: typeof parsed.autoBackup === 'boolean' ? parsed.autoBackup : true,
    };
  } catch {
    return {
      repo: DEFAULT_GITHUB_REPO,
      filePath: DEFAULT_GITHUB_FILE_PATH,
      token: '',
      autoBackup: true,
    };
  }
}

export function saveGitHubSyncConfig(config: GitHubSyncConfig): void {
  try {
    localStorage.setItem(GITHUB_CONFIG_KEY, JSON.stringify(config));
  } catch {
    // Ignore storage quota errors
  }
}

export function loadGitHubSyncMeta(): GitHubSyncMeta {
  try {
    const raw = localStorage.getItem(GITHUB_META_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw) as GitHubSyncMeta;
    return parsed && typeof parsed === 'object' ? parsed : {};
  } catch {
    return {};
  }
}

export function saveGitHubSyncMeta(meta: GitHubSyncMeta): void {
  try {
    localStorage.setItem(GITHUB_META_KEY, JSON.stringify(meta));
  } catch {
    // Ignore storage quota errors
  }
}

export function parsePersistedStore(rawText: string): PersistedStore | null {
  try {
    const parsed = JSON.parse(rawText) as unknown;
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      return null;
    }
    const obj = parsed as Record<string, unknown>;
    const hasKnownField =
      'tracking' in obj || 'customItems' in obj || 'version' in obj;
    if (!hasKnownField) {
      return null;
    }
    if (
      obj.tracking !== undefined &&
      (typeof obj.tracking !== 'object' || obj.tracking === null || Array.isArray(obj.tracking))
    ) {
      return null;
    }
    if (obj.customItems !== undefined && !Array.isArray(obj.customItems)) {
      return null;
    }
    return {
      version: 1,
      tracking: (obj.tracking as PersistedStore['tracking'] | undefined) ?? {},
      customItems: Array.isArray(obj.customItems)
        ? (obj.customItems as PersistedStore['customItems'])
        : [],
    };
  } catch {
    return null;
  }
}

function buildGitHubHeaders(token: string, withJsonBody = false): Record<string, string> {
  const headers: Record<string, string> = {
    Accept: 'application/vnd.github+json',
    'X-GitHub-Api-Version': '2022-11-28',
  };
  const trimmedToken = token.trim();
  if (trimmedToken) {
    headers.Authorization = `Bearer ${trimmedToken}`;
  }
  if (withJsonBody) {
    headers['Content-Type'] = 'application/json';
  }
  return headers;
}

async function extractGitHubErrorMessage(res: Response): Promise<string> {
  try {
    const data = (await res.json()) as { message?: string };
    if (data && typeof data.message === 'string' && data.message.trim()) {
      return data.message.trim();
    }
  } catch {
    // Ignore JSON parse failures
  }
  return res.statusText || `HTTP ${res.status}`;
}

interface GitHubContentResponse {
  sha?: string;
  content?: string;
  encoding?: string;
  html_url?: string;
}

async function fetchRemoteFileMetadata(
  owner: string,
  repo: string,
  filePath: string,
  token: string
): Promise<{ exists: boolean; sha?: string; content?: string; encoding?: string; htmlUrl?: string }> {
  const encodedPath = encodeContentsPath(filePath);
  const url = `https://api.github.com/repos/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}/contents/${encodedPath}`;
  const res = await fetch(url, {
    method: 'GET',
    cache: 'no-store',
    headers: buildGitHubHeaders(token),
  });

  if (res.status === 404) {
    return { exists: false };
  }
  if (res.status === 401) {
    throw new Error('GitHub authentication failed (401). Please check your access token.');
  }
  if (res.status === 403) {
    const detail = await extractGitHubErrorMessage(res);
    throw new Error(
      `GitHub access denied (403): ${detail}. Ensure your token has Contents permissions for ${owner}/${repo}.`
    );
  }
  if (!res.ok) {
    const detail = await extractGitHubErrorMessage(res);
    throw new Error(`GitHub request failed (${res.status}): ${detail}`);
  }

  const data = (await res.json()) as GitHubContentResponse | GitHubContentResponse[];
  if (Array.isArray(data)) {
    throw new Error(`"${filePath}" is a directory in ${owner}/${repo}, not a JSON file.`);
  }

  return {
    exists: true,
    sha: data.sha,
    content: data.content,
    encoding: data.encoding,
    htmlUrl: data.html_url,
  };
}

export async function backupStoreToGitHub(
  store: PersistedStore,
  config: GitHubSyncConfig,
  cachedSha?: string | null
): Promise<{ sha: string; htmlUrl?: string; committedAt: string }> {
  const token = config.token.trim();
  if (!token) {
    throw new Error('Enter a GitHub access token to back up your collection.');
  }
  const parsedRepo = normalizeGitHubRepo(config.repo);
  if (!parsedRepo) {
    throw new Error('Repository must be in "owner/repo" format (e.g. howardchung/data).');
  }
  const filePath = normalizeGitHubFilePath(config.filePath);
  const { owner, repo, fullName } = parsedRepo;

  const jsonPayload = JSON.stringify(store, null, 2);
  const contentBase64 = utf8ToBase64(jsonPayload);

  let targetSha = cachedSha ?? undefined;
  let existingHtmlUrl: string | undefined;

  if (!targetSha) {
    const remote = await fetchRemoteFileMetadata(owner, repo, filePath, token);
    if (remote.exists) {
      targetSha = remote.sha;
      existingHtmlUrl = remote.htmlUrl;
      if (remote.content && remote.encoding === 'base64' && remote.sha) {
        try {
          if (base64ToUtf8(remote.content) === jsonPayload) {
            return {
              sha: remote.sha,
              htmlUrl: existingHtmlUrl,
              committedAt: new Date().toISOString(),
            };
          }
        } catch {
          // Proceed with PUT if existing file cannot be decoded
        }
      }
    }
  }

  const encodedPath = encodeContentsPath(filePath);
  const putUrl = `https://api.github.com/repos/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}/contents/${encodedPath}`;

  const activeCount = Object.values(store.tracking).filter((t) => t.status !== 'unowned').length;
  const commitMessage = `Backup TrinketShelf state (${activeCount} tracked, ${store.customItems.length} custom)`;

  const performPut = async (sha?: string): Promise<Response> =>
    fetch(putUrl, {
      method: 'PUT',
      cache: 'no-store',
      headers: buildGitHubHeaders(token, true),
      body: JSON.stringify({
        message: commitMessage,
        content: contentBase64,
        ...(sha ? { sha } : {}),
      }),
    });

  let res = await performPut(targetSha);

  // Retry once if our cached SHA became stale due to an update from another device
  if (res.status === 409 || res.status === 422) {
    const fresh = await fetchRemoteFileMetadata(owner, repo, filePath, token);
    res = await performPut(fresh.sha);
  }

  if (res.status === 401) {
    throw new Error('GitHub authentication failed (401). Please check your access token.');
  }
  if (res.status === 403) {
    const detail = await extractGitHubErrorMessage(res);
    throw new Error(
      `GitHub write denied (403): ${detail}. Ensure your token grants Contents read & write permission on ${fullName}.`
    );
  }
  if (res.status === 404) {
    throw new Error(
      `Repository "${fullName}" not found or token lacks Contents write access (404).`
    );
  }
  if (!res.ok) {
    const detail = await extractGitHubErrorMessage(res);
    throw new Error(`GitHub backup failed (${res.status}): ${detail}`);
  }

  const putData = (await res.json()) as {
    content?: { sha?: string; html_url?: string };
  };

  return {
    sha: putData.content?.sha ?? targetSha ?? '',
    htmlUrl: putData.content?.html_url ?? existingHtmlUrl,
    committedAt: new Date().toISOString(),
  };
}

export async function restoreStoreFromGitHub(
  config: GitHubSyncConfig
): Promise<{
  store: PersistedStore;
  sha: string;
  htmlUrl?: string;
  trackedCount: number;
  customCount: number;
}> {
  const parsedRepo = normalizeGitHubRepo(config.repo);
  if (!parsedRepo) {
    throw new Error('Repository must be in "owner/repo" format (e.g. howardchung/data).');
  }
  const filePath = normalizeGitHubFilePath(config.filePath);
  const token = config.token.trim();
  const { owner, repo, fullName } = parsedRepo;

  const remote = await fetchRemoteFileMetadata(owner, repo, filePath, token);
  if (!remote.exists) {
    if (!token) {
      throw new Error(
        `No backup found at ${fullName}/${filePath}. If ${fullName} is private, enter your GitHub access token first.`
      );
    }
    throw new Error(
      `No backup found at ${fullName}/${filePath} (or token does not have read access to ${fullName}).`
    );
  }

  let rawText: string | null = null;
  if (remote.content && remote.encoding === 'base64') {
    rawText = base64ToUtf8(remote.content);
  } else if (remote.sha) {
    // Fallback to Git Blobs API when file exceeds 1 MB Contents API inline limit
    const blobUrl = `https://api.github.com/repos/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}/git/blobs/${encodeURIComponent(remote.sha)}`;
    const blobRes = await fetch(blobUrl, {
      method: 'GET',
      cache: 'no-store',
      headers: buildGitHubHeaders(token),
    });
    if (!blobRes.ok) {
      const detail = await extractGitHubErrorMessage(blobRes);
      throw new Error(`Failed to download backup blob (${blobRes.status}): ${detail}`);
    }
    const blobData = (await blobRes.json()) as { content?: string; encoding?: string };
    if (blobData.content && blobData.encoding === 'base64') {
      rawText = base64ToUtf8(blobData.content);
    }
  }

  if (!rawText) {
    throw new Error(`Backup file ${filePath} in ${fullName} was empty or unreadable.`);
  }

  const store = parsePersistedStore(rawText);
  if (!store) {
    throw new Error(`"${filePath}" in ${fullName} is not a valid TrinketShelf backup JSON.`);
  }

  const trackedCount = Object.values(store.tracking).filter((t) => t.status !== 'unowned').length;
  return {
    store,
    sha: remote.sha ?? '',
    htmlUrl: remote.htmlUrl,
    trackedCount,
    customCount: store.customItems.length,
  };
}
