import { useCallback, useEffect, useRef, useState } from 'react';
import type { PersistedStore } from '../types';
import {
  backupStoreToGitHub,
  type GitHubSyncConfig,
  type GitHubSyncMeta,
  loadGitHubSyncConfig,
  loadGitHubSyncMeta,
  normalizeGitHubFilePath,
  normalizeGitHubRepo,
  restoreStoreFromGitHub,
  saveGitHubSyncConfig,
  saveGitHubSyncMeta,
} from '../utils/githubBackup';

export type GitHubSyncStatus =
  | 'idle'
  | 'pending'
  | 'backing-up'
  | 'restoring'
  | 'synced'
  | 'error';

const AUTO_BACKUP_DEBOUNCE_MS = 3000;

export function useGitHubSync({
  store,
  mutationVersion,
  onRestoreStore,
}: {
  store: PersistedStore;
  mutationVersion: number;
  onRestoreStore: (nextStore: PersistedStore) => void;
}) {
  const [config, setConfig] = useState<GitHubSyncConfig>(loadGitHubSyncConfig);
  const [meta, setMeta] = useState<GitHubSyncMeta>(loadGitHubSyncMeta);
  const [baseStatus, setBaseStatus] = useState<'idle' | 'backing-up' | 'restoring' | 'synced' | 'error'>(
    () => {
      const initialMeta = loadGitHubSyncMeta();
      return initialMeta.lastBackupAt || initialMeta.lastRestoreAt ? 'synced' : 'idle';
    }
  );
  const [syncedVersion, setSyncedVersion] = useState(0);
  const [error, setError] = useState<string | null>(null);

  const storeRef = useRef(store);
  const configRef = useRef(config);
  const metaRef = useRef(meta);
  const mutationVersionRef = useRef(mutationVersion);
  const syncedVersionRef = useRef(0);
  const inFlightRef = useRef(false);
  const debounceTimerRef = useRef<number | null>(null);

  useEffect(() => {
    storeRef.current = store;
  }, [store]);

  useEffect(() => {
    configRef.current = config;
  }, [config]);

  useEffect(() => {
    metaRef.current = meta;
  }, [meta]);

  useEffect(() => {
    mutationVersionRef.current = mutationVersion;
  }, [mutationVersion]);

  const clearDebounce = useCallback(() => {
    if (debounceTimerRef.current !== null) {
      window.clearTimeout(debounceTimerRef.current);
      debounceTimerRef.current = null;
    }
  }, []);

  const updateConfig = useCallback((patch: Partial<GitHubSyncConfig>) => {
    setConfig((prev) => {
      const next = { ...prev, ...patch };
      saveGitHubSyncConfig(next);
      configRef.current = next;
      return next;
    });
    setError(null);
    setBaseStatus((prev) => (prev === 'error' ? 'idle' : prev));
  }, []);

  const updateMeta = useCallback((nextMeta: GitHubSyncMeta) => {
    metaRef.current = nextMeta;
    setMeta(nextMeta);
    saveGitHubSyncMeta(nextMeta);
  }, []);

  const executeBackup = useCallback(
    async (activeConfig: GitHubSyncConfig): Promise<{ ok: boolean; message: string }> => {
      if (inFlightRef.current) {
        return { ok: false, message: 'A GitHub sync operation is already in progress.' };
      }

      const parsedRepo = normalizeGitHubRepo(activeConfig.repo);
      if (!parsedRepo) {
        const msg = 'Repository must be in "owner/repo" format (e.g. howardchung/data).';
        setBaseStatus('error');
        setError(msg);
        return { ok: false, message: msg };
      }
      const normalizedPath = normalizeGitHubFilePath(activeConfig.filePath);

      inFlightRef.current = true;
      setBaseStatus('backing-up');
      setError(null);

      const snapshotStore = storeRef.current;
      const snapshotVersion = mutationVersionRef.current;
      const currentMeta = metaRef.current;
      const cachedSha =
        currentMeta.lastRepo === parsedRepo.fullName &&
        currentMeta.lastFilePath === normalizedPath
          ? currentMeta.lastSha
          : undefined;

      try {
        const result = await backupStoreToGitHub(snapshotStore, activeConfig, cachedSha);
        const nextSynced = Math.max(syncedVersionRef.current, snapshotVersion);
        syncedVersionRef.current = nextSynced;
        setSyncedVersion(nextSynced);
        updateMeta({
          ...metaRef.current,
          lastBackupAt: result.committedAt,
          lastSha: result.sha,
          lastRepo: parsedRepo.fullName,
          lastFilePath: normalizedPath,
          htmlUrl: result.htmlUrl ?? metaRef.current.htmlUrl,
        });
        setBaseStatus('synced');
        setError(null);
        return {
          ok: true,
          message: `Backed up state to ${parsedRepo.fullName}/${normalizedPath}`,
        };
      } catch (err) {
        const msg = err instanceof Error ? err.message : 'Failed to back up state to GitHub.';
        setBaseStatus('error');
        setError(msg);
        return { ok: false, message: msg };
      } finally {
        inFlightRef.current = false;
        // If new mutations happened while this backup was in flight, schedule another flush
        if (
          mutationVersionRef.current > syncedVersionRef.current &&
          configRef.current.autoBackup &&
          configRef.current.token.trim() &&
          navigator.onLine
        ) {
          clearDebounce();
          debounceTimerRef.current = window.setTimeout(() => {
            debounceTimerRef.current = null;
            void executeBackup(configRef.current);
          }, AUTO_BACKUP_DEBOUNCE_MS);
        }
      }
    },
    [clearDebounce, updateMeta]
  );

  const backupNow = useCallback(
    async (overrideConfig?: GitHubSyncConfig): Promise<{ ok: boolean; message: string }> => {
      clearDebounce();
      const activeConfig = overrideConfig ?? configRef.current;
      if (overrideConfig) {
        setConfig(overrideConfig);
        saveGitHubSyncConfig(overrideConfig);
        configRef.current = overrideConfig;
      }
      return executeBackup(activeConfig);
    },
    [clearDebounce, executeBackup]
  );

  const restoreNow = useCallback(
    async (overrideConfig?: GitHubSyncConfig): Promise<{ ok: boolean; message: string }> => {
      clearDebounce();
      if (inFlightRef.current) {
        return { ok: false, message: 'Please wait for the current sync operation to finish.' };
      }

      const activeConfig = overrideConfig ?? configRef.current;
      if (overrideConfig) {
        setConfig(overrideConfig);
        saveGitHubSyncConfig(overrideConfig);
        configRef.current = overrideConfig;
      }

      const parsedRepo = normalizeGitHubRepo(activeConfig.repo);
      if (!parsedRepo) {
        const msg = 'Repository must be in "owner/repo" format (e.g. howardchung/data).';
        setBaseStatus('error');
        setError(msg);
        return { ok: false, message: msg };
      }
      const normalizedPath = normalizeGitHubFilePath(activeConfig.filePath);

      inFlightRef.current = true;
      setBaseStatus('restoring');
      setError(null);

      try {
        const result = await restoreStoreFromGitHub(activeConfig);
        const currentVer = mutationVersionRef.current;
        syncedVersionRef.current = currentVer;
        setSyncedVersion(currentVer);
        onRestoreStore(result.store);
        updateMeta({
          ...metaRef.current,
          lastRestoreAt: new Date().toISOString(),
          lastSha: result.sha,
          lastRepo: parsedRepo.fullName,
          lastFilePath: normalizedPath,
          htmlUrl: result.htmlUrl ?? metaRef.current.htmlUrl,
        });
        setBaseStatus('synced');
        setError(null);
        const summaryParts = [`${result.trackedCount.toLocaleString()} tracked`];
        if (result.customCount > 0) {
          summaryParts.push(`${result.customCount.toLocaleString()} custom`);
        }
        return {
          ok: true,
          message: `Restored from ${parsedRepo.fullName} (${summaryParts.join(', ')})`,
        };
      } catch (err) {
        const msg = err instanceof Error ? err.message : 'Failed to restore state from GitHub.';
        setBaseStatus('error');
        setError(msg);
        return { ok: false, message: msg };
      } finally {
        inFlightRef.current = false;
      }
    },
    [clearDebounce, onRestoreStore, updateMeta]
  );

  // Debounced auto-backup whenever the user modifies collection state
  useEffect(() => {
    if (mutationVersion <= syncedVersionRef.current) return;
    if (!config.autoBackup || !config.token.trim()) return;
    if (!navigator.onLine || inFlightRef.current) return;

    clearDebounce();
    debounceTimerRef.current = window.setTimeout(() => {
      debounceTimerRef.current = null;
      void executeBackup(configRef.current);
    }, AUTO_BACKUP_DEBOUNCE_MS);

    return clearDebounce;
  }, [
    mutationVersion,
    config.autoBackup,
    config.token,
    config.repo,
    config.filePath,
    clearDebounce,
    executeBackup,
  ]);

  // Flush pending auto-backup when device reconnects
  useEffect(() => {
    const handleOnline = () => {
      if (
        mutationVersionRef.current > syncedVersionRef.current &&
        configRef.current.autoBackup &&
        configRef.current.token.trim() &&
        !inFlightRef.current
      ) {
        clearDebounce();
        debounceTimerRef.current = window.setTimeout(() => {
          debounceTimerRef.current = null;
          void executeBackup(configRef.current);
        }, 600);
      }
    };
    window.addEventListener('online', handleOnline);
    return () => window.removeEventListener('online', handleOnline);
  }, [clearDebounce, executeBackup]);

  const isConfigured = config.token.trim().length > 0;
  const hasUnsyncedChanges = mutationVersion > syncedVersion;
  const status: GitHubSyncStatus =
    baseStatus === 'backing-up' || baseStatus === 'restoring' || baseStatus === 'error'
      ? baseStatus
      : hasUnsyncedChanges && config.autoBackup && isConfigured
      ? 'pending'
      : baseStatus;

  return {
    config,
    meta,
    status,
    error,
    isConfigured,
    hasUnsyncedChanges,
    updateConfig,
    backupNow,
    restoreNow,
  };
}
