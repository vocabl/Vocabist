import AsyncStorage from '@react-native-async-storage/async-storage';
import { OfflineDatabase, SyncCoordinator } from './engine';
import type { StorageAdapter } from './types';

const asyncStorageAdapter: StorageAdapter = {
  getItem: (k) => AsyncStorage.getItem(k),
  setItem: (k, v) => AsyncStorage.setItem(k, v),
  removeItem: (k) => AsyncStorage.removeItem(k),
};

export const offlineDb = new OfflineDatabase(asyncStorageAdapter);
export const syncCoordinator = new SyncCoordinator(offlineDb);

const DEVICE_ID_KEY = 'vocabist_device_id_v1';

export async function getOrCreateDeviceId(): Promise<string> {
  const existing = await AsyncStorage.getItem(DEVICE_ID_KEY);
  if (existing && existing.length >= 8) return existing;
  const generated = `dev_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 10)}`;
  await AsyncStorage.setItem(DEVICE_ID_KEY, generated);
  return generated;
}
