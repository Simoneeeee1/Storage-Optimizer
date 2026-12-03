import { useCallback, useEffect, useRef, useState } from 'react';
import { API } from './api';

export default function useStorageData() {
  const [data, setData] = useState({ notifications: [], exceptions: [], status: null });
  const [duplicates, setDuplicates] = useState({});
  const [loadingDuplicates, setLoadingDuplicates] = useState(false);
  const [revision, setRevision] = useState(0);
  const [connectionError, setConnectionError] = useState(false);
  const [duplicateError, setDuplicateError] = useState(false);
  const dataSequence = useRef(0);
  const duplicateSequence = useRef(0);
  const wasScanning = useRef(false);

  const fetchDuplicates = useCallback(async (showLoading = false) => {
    const sequence = ++duplicateSequence.current;
    if (showLoading) setLoadingDuplicates(true);
    try {
      const response = await fetch(`${API}/duplicates`, { signal: AbortSignal.timeout(12000) });
      if (!response.ok) throw new Error(`Errore ${response.status}`);
      const value = await response.json();
      if (sequence === duplicateSequence.current) {
        setDuplicates(value);
        setDuplicateError(false);
      }
    } catch (error) {
      // Conserviamo l'ultimo elenco valido, ma segnaliamo che non e aggiornato.
      if (sequence === duplicateSequence.current) setDuplicateError(true);
    }
    finally { if (sequence === duplicateSequence.current) setLoadingDuplicates(false); }
  }, []);

  const fetchData = useCallback(async () => {
    const sequence = ++dataSequence.current;
    const names = ['notifications', 'exceptions', 'status'];
    const responses = await Promise.allSettled(names.map(async name => {
      const response = await fetch(`${API}/${name}`, { signal: AbortSignal.timeout(12000) });
      if (!response.ok) throw new Error(`Errore ${response.status}`);
      return response.json();
    }));
    if (sequence !== dataSequence.current) return;
    const changes = {};
    responses.forEach((result, index) => { if (result.status === 'fulfilled') changes[names[index]] = result.value; });
    setData(previous => ({ ...previous, ...changes }));
    setConnectionError(responses.some(result => result.status !== 'fulfilled'));
    setRevision(value => value + 1);
  }, []);

  useEffect(() => {
    let running = false;
    const refresh = async (initial = false) => {
      if (running || document.hidden) return;
      running = true;
      try { await Promise.all([fetchData(), fetchDuplicates(initial)]); }
      finally { running = false; }
    };
    const onFocus = () => refresh();
    refresh(true);
    const interval = setInterval(onFocus, 10000);
    window.addEventListener('focus', onFocus);
    document.addEventListener('visibilitychange', onFocus);
    return () => {
      clearInterval(interval);
      window.removeEventListener('focus', onFocus);
      document.removeEventListener('visibilitychange', onFocus);
    };
  }, [fetchData, fetchDuplicates]);

  useEffect(() => {
    const scanning = data.status?.scan_running ?? false;
    if (wasScanning.current && !scanning) fetchDuplicates();
    wasScanning.current = scanning;
    if (!scanning) return;
    const interval = setInterval(fetchData, 3000);
    return () => clearInterval(interval);
  }, [data.status?.scan_running, fetchData, fetchDuplicates]);

  const invalidateDuplicates = useCallback(() => { duplicateSequence.current++; }, []);
  return { ...data, duplicates, setDuplicates, loadingDuplicates, revision, connectionError: connectionError || duplicateError, fetchData, fetchDuplicates, invalidateDuplicates };
}
