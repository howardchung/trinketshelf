import { type ChangeEvent, useRef, useState } from 'react';
import {
  AlertCircle,
  Check,
  CloudDownload,
  CloudUpload,
  Download,
  ExternalLink,
  Eye,
  EyeOff,
  RefreshCw,
  Upload,
  X,
} from 'lucide-react';
import type { GitHubSyncStatus } from '../hooks/useGitHubSync';
import {
  DEFAULT_GITHUB_FILE_PATH,
  DEFAULT_GITHUB_REPO,
  type GitHubSyncConfig,
  type GitHubSyncMeta,
  normalizeGitHubFilePath,
  normalizeGitHubRepo,
} from '../utils/githubBackup';

interface GitHubSyncModalProps {
  config: GitHubSyncConfig;
  meta: GitHubSyncMeta;
  status: GitHubSyncStatus;
  error: string | null;
  hasUnsyncedChanges: boolean;
  onUpdateConfig: (patch: Partial<GitHubSyncConfig>) => void;
  onBackupNow: () => Promise<void>;
  onRestoreNow: () => Promise<void>;
  onExportJson: () => void;
  onImportJson: (rawText: string) => void;
  onClose: () => void;
}

function formatSyncTimestamp(iso?: string): string | null {
  if (!iso) return null;
  try {
    return new Date(iso).toLocaleString(undefined, {
      dateStyle: 'medium',
      timeStyle: 'short',
    });
  } catch {
    return iso;
  }
}

export function GitHubSyncModal({
  config,
  meta,
  status,
  error,
  hasUnsyncedChanges,
  onUpdateConfig,
  onBackupNow,
  onRestoreNow,
  onExportJson,
  onImportJson,
  onClose,
}: GitHubSyncModalProps) {
  const [showToken, setShowToken] = useState(false);
  const [confirmingRestore, setConfirmingRestore] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const isBusy = status === 'backing-up' || status === 'restoring';
  const hasToken = config.token.trim().length > 0;
  const parsedRepo = normalizeGitHubRepo(config.repo);
  const effectiveRepo = parsedRepo?.fullName ?? DEFAULT_GITHUB_REPO;
  const effectivePath = normalizeGitHubFilePath(config.filePath);

  const lastBackupText = formatSyncTimestamp(meta.lastBackupAt);
  const lastRestoreText = formatSyncTimestamp(meta.lastRestoreAt);

  const handleRestoreClick = async () => {
    if (hasUnsyncedChanges && !confirmingRestore) {
      setConfirmingRestore(true);
      return;
    }
    setConfirmingRestore(false);
    await onRestoreNow();
  };

  const handleImportFile = (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      onImportJson(String(reader.result ?? ''));
    };
    reader.readAsText(file);
    e.target.value = '';
  };

  return (
    <div className="modal-backdrop" onClick={onClose} role="dialog" aria-modal="true">
      <div className="modal-card" onClick={(e) => e.stopPropagation()}>
        <div className="modal-header">
          <div>
            <h3>Settings & Backup</h3>
            <span style={{ fontSize: '0.8rem', color: 'var(--text-secondary)' }}>
              GitHub Sync ({effectiveRepo}/{effectivePath}) & Local JSON
            </span>
          </div>
          <button
            type="button"
            className="btn btn-icon-only"
            onClick={onClose}
            aria-label="Close"
          >
            <X size={18} />
          </button>
        </div>

        <div className="modal-body">
          {error ? (
            <div className="gh-status-banner gh-status-error" role="alert">
              <AlertCircle size={16} style={{ flexShrink: 0, marginTop: 1 }} />
              <div>
                <div style={{ fontWeight: 700 }}>Sync Error</div>
                <div style={{ marginTop: 2 }}>{error}</div>
              </div>
            </div>
          ) : status === 'backing-up' || status === 'restoring' ? (
            <div className="gh-status-banner gh-status-pending">
              <RefreshCw size={16} className="spin-icon" style={{ flexShrink: 0 }} />
              <span>
                {status === 'backing-up'
                  ? `Backing up shelf state to ${effectiveRepo}…`
                  : `Restoring shelf state from ${effectiveRepo}…`}
              </span>
            </div>
          ) : lastBackupText || lastRestoreText ? (
            <div className="gh-status-banner gh-status-ok">
              <Check size={16} style={{ flexShrink: 0, marginTop: 2 }} />
              <div style={{ flex: 1 }}>
                {lastBackupText && <div>Last backed up: {lastBackupText}</div>}
                {lastRestoreText && <div>Last restored: {lastRestoreText}</div>}
                {hasUnsyncedChanges && (
                  <div style={{ marginTop: 2, fontWeight: 600 }}>
                    Local changes queued for backup
                  </div>
                )}
              </div>
              {meta.htmlUrl && (
                <a
                  href={meta.htmlUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="gh-file-link"
                  title="View backup file on GitHub"
                >
                  <span>View</span>
                  <ExternalLink size={12} />
                </a>
              )}
            </div>
          ) : (
            <div className="gh-status-banner gh-status-neutral">
              <span>
                Supply a GitHub Personal Access Token to automatically back up your collection
                state to <strong>{DEFAULT_GITHUB_REPO}</strong> or restore an existing backup.
              </span>
            </div>
          )}

          <div className="field-group">
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
              <label className="field-label" htmlFor="gh-repo">
                GitHub Repository
              </label>
              {config.repo.trim() !== '' && config.repo.trim() !== DEFAULT_GITHUB_REPO && (
                <button
                  type="button"
                  className="gh-inline-reset"
                  onClick={() => onUpdateConfig({ repo: DEFAULT_GITHUB_REPO })}
                >
                  Reset to {DEFAULT_GITHUB_REPO}
                </button>
              )}
            </div>
            <input
              id="gh-repo"
              type="text"
              className="field-input"
              placeholder={DEFAULT_GITHUB_REPO}
              value={config.repo}
              spellCheck={false}
              autoComplete="off"
              onChange={(e) => onUpdateConfig({ repo: e.target.value })}
              onBlur={() => {
                if (!config.repo.trim()) {
                  onUpdateConfig({ repo: DEFAULT_GITHUB_REPO });
                } else if (parsedRepo && config.repo !== parsedRepo.fullName) {
                  onUpdateConfig({ repo: parsedRepo.fullName });
                }
              }}
            />
          </div>

          <div className="field-group">
            <label className="field-label" htmlFor="gh-filepath">
              Backup File Path
            </label>
            <input
              id="gh-filepath"
              type="text"
              className="field-input"
              placeholder={DEFAULT_GITHUB_FILE_PATH}
              value={config.filePath}
              spellCheck={false}
              autoComplete="off"
              onChange={(e) => onUpdateConfig({ filePath: e.target.value })}
              onBlur={() => {
                onUpdateConfig({ filePath: normalizeGitHubFilePath(config.filePath) });
              }}
            />
          </div>

          <div className="field-group">
            <label className="field-label" htmlFor="gh-token">
              GitHub Access Token
            </label>
            <div className="gh-token-wrap">
              <input
                id="gh-token"
                type={showToken ? 'text' : 'password'}
                className="field-input"
                style={{ paddingRight: 42 }}
                placeholder="github_pat_... or ghp_..."
                value={config.token}
                spellCheck={false}
                autoComplete="off"
                onChange={(e) => onUpdateConfig({ token: e.target.value })}
              />
              <button
                type="button"
                className="gh-token-toggle"
                onClick={() => setShowToken((v) => !v)}
                aria-label={showToken ? 'Hide access token' : 'Show access token'}
                title={showToken ? 'Hide access token' : 'Show access token'}
              >
                {showToken ? <EyeOff size={16} /> : <Eye size={16} />}
              </button>
            </div>
            <span style={{ fontSize: '0.76rem', color: 'var(--text-secondary)', lineHeight: 1.4 }}>
              Saved locally in this browser. Requires <strong>Contents: Read and write</strong>{' '}
              permission on <code>{effectiveRepo}</code> (or <code>repo</code> scope for classic
              tokens).
            </span>
          </div>

          <label className="gh-checkbox-row">
            <input
              type="checkbox"
              checked={config.autoBackup}
              onChange={(e) => onUpdateConfig({ autoBackup: e.target.checked })}
            />
            <div>
              <div style={{ fontSize: '0.86rem', fontWeight: 700 }}>
                Automatic backup on changes
              </div>
              <div style={{ fontSize: '0.77rem', color: 'var(--text-secondary)' }}>
                Automatically commits updated state to GitHub whenever you edit your collection
              </div>
            </div>
          </label>

          {confirmingRestore && (
            <div className="gh-status-banner gh-status-pending" role="alert">
              <div style={{ flex: 1 }}>
                You have unsynced local changes. Restoring from GitHub will overwrite them.
              </div>
              <button
                type="button"
                className="btn"
                style={{ padding: '5px 10px', fontSize: '0.78rem' }}
                onClick={() => setConfirmingRestore(false)}
              >
                Cancel
              </button>
            </div>
          )}

          <div className="gh-actions-row">
            <button
              type="button"
              className="btn btn-primary"
              disabled={isBusy || !hasToken || !parsedRepo}
              onClick={() => {
                setConfirmingRestore(false);
                void onBackupNow();
              }}
            >
              <CloudUpload size={16} />
              <span>{status === 'backing-up' ? 'Backing Up…' : 'Back Up to GitHub'}</span>
            </button>

            <button
              type="button"
              className="btn"
              disabled={isBusy || !parsedRepo}
              onClick={() => void handleRestoreClick()}
            >
              <CloudDownload size={16} />
              <span>
                {status === 'restoring'
                  ? 'Restoring…'
                  : confirmingRestore
                  ? 'Confirm Restore'
                  : 'Restore from GitHub'}
              </span>
            </button>
          </div>

          <div className="gh-section-divider" />

          <div className="field-group">
            <span className="field-label">Local JSON Backup</span>
            <div className="gh-actions-row">
              <button
                type="button"
                className="btn"
                onClick={onExportJson}
              >
                <Download size={16} />
                <span>Export JSON</span>
              </button>

              <button
                type="button"
                className="btn"
                onClick={() => fileInputRef.current?.click()}
              >
                <Upload size={16} />
                <span>Import JSON</span>
              </button>
              <input
                ref={fileInputRef}
                type="file"
                accept="application/json"
                onChange={handleImportFile}
                hidden
              />
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
