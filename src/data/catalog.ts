import type { CatalogItem, CollectionId, CollectionMeta, TopLevelShelfId } from '../types';
import {
  POKEMON_SETS,
  POKEMON_TOTAL_GM_CARDS,
  setPokemonSets,
  type PokemonSetMeta,
} from './pokemonSets';
import { setEstimatedPriceIds, setItemPrices } from './prices';

export interface TopLevelShelfMeta {
  id: TopLevelShelfId;
  name: string;
  subtitle: string;
  maker: string;
  accent: string;
  accentSoft: string;
  accentText: string;
  emoji: string;
  collectionIds: CollectionId[];
}

interface ShelfJson<C = CollectionMeta> {
  collections: C[];
  items: CatalogItem[];
}

export const SONNY_REGULAR_IDS: CollectionId[] = [];
export const SONNY_LIMITED_IDS: CollectionId[] = [];
export const SONNY_HIPPERS_IDS: CollectionId[] = [];
export const SONNY_UNREFINED_IDS: CollectionId[] = [];
export const SONNY_ARTIST_IDS: CollectionId[] = [];
export const SONNY_SPECIAL_IDS: CollectionId[] = [];
export const SONNY_VINTAGE_IDS: CollectionId[] = [];
export const SONNY_SERIES_IDS: CollectionId[] = [];

export const SKULLPANDA_SERIES_IDS: CollectionId[] = [];
export const SMISKI_SERIES_IDS: CollectionId[] = [];
export const TINYTINY_SERIES_IDS: CollectionId[] = [];
export const JELLYCAT_SERIES_IDS: CollectionId[] = [];
export const ZSIGA_SERIES_IDS: CollectionId[] = [];
export const SYLVANIAN_SERIES_IDS: CollectionId[] = [];
export const POKEMON_SERIES_IDS: CollectionId[] = [];

export const TOP_LEVEL_SHELVES: TopLevelShelfMeta[] = [];
export const COLLECTIONS: CollectionMeta[] = [];
export const DEFAULT_ITEMS: CatalogItem[] = [];

function replaceArray<T>(target: T[], next: T[]): void {
  target.length = 0;
  target.push(...next);
}

async function fetchJson<T>(url: string): Promise<T> {
  const res = await fetch(url);
  if (!res.ok) {
    throw new Error(`Failed to load ${url} (${res.status})`);
  }
  return (await res.json()) as T;
}

let loadedPromise: Promise<void> | null = null;

export function loadAllCatalogData(): Promise<void> {
  if (loadedPromise) return loadedPromise;

  loadedPromise = (async () => {
    const [
      sonnyAngel,
      smiski,
      skullpanda,
      tinytiny,
      sylvanian,
      zsiga,
      jellycat,
      pokemonTcg,
      prices,
      estimatedPriceIds,
    ] = await Promise.all([
      fetchJson<ShelfJson>('/data/sonny-angel.json'),
      fetchJson<ShelfJson>('/data/smiski.json'),
      fetchJson<ShelfJson>('/data/skullpanda.json'),
      fetchJson<ShelfJson>('/data/tinytiny.json'),
      fetchJson<ShelfJson>('/data/sylvanian-families.json'),
      fetchJson<ShelfJson>('/data/zsiga.json'),
      fetchJson<ShelfJson>('/data/jellycat.json'),
      fetchJson<ShelfJson<PokemonSetMeta>>('/data/pokemon-tcg.json'),
      fetchJson<Record<string, number>>('/data/prices.json'),
      fetchJson<string[]>('/data/prices-estimated.json').catch(() => [] as string[]),
    ]);

    setPokemonSets(pokemonTcg.collections);
    setItemPrices(prices);
    setEstimatedPriceIds(estimatedPriceIds);

    const sonnyByCategory = (cat: NonNullable<CollectionMeta['sonnyCategory']>) =>
      sonnyAngel.collections.filter((c) => c.sonnyCategory === cat).map((c) => c.id);

    replaceArray(SONNY_REGULAR_IDS, sonnyByCategory('regular'));
    replaceArray(SONNY_HIPPERS_IDS, sonnyByCategory('hippers'));
    replaceArray(SONNY_LIMITED_IDS, sonnyByCategory('limited'));
    replaceArray(SONNY_VINTAGE_IDS, sonnyByCategory('vintage'));
    replaceArray(SONNY_UNREFINED_IDS, sonnyByCategory('unrefined'));
    replaceArray(SONNY_ARTIST_IDS, sonnyByCategory('artist'));
    replaceArray(SONNY_SPECIAL_IDS, sonnyByCategory('special'));
    replaceArray(SONNY_SERIES_IDS, sonnyAngel.collections.map((c) => c.id));

    replaceArray(SMISKI_SERIES_IDS, smiski.collections.map((c) => c.id));
    replaceArray(SKULLPANDA_SERIES_IDS, skullpanda.collections.map((c) => c.id));
    replaceArray(TINYTINY_SERIES_IDS, tinytiny.collections.map((c) => c.id));
    replaceArray(SYLVANIAN_SERIES_IDS, sylvanian.collections.map((c) => c.id));
    replaceArray(ZSIGA_SERIES_IDS, zsiga.collections.map((c) => c.id));
    replaceArray(JELLYCAT_SERIES_IDS, jellycat.collections.map((c) => c.id));
    replaceArray(POKEMON_SERIES_IDS, POKEMON_SETS.map((s) => s.id));

    replaceArray(TOP_LEVEL_SHELVES, [
      {
        id: 'sonny-angel',
        name: 'Sonny Angel',
        subtitle: `${SONNY_SERIES_IDS.length} Official Series · Regular, Hippers, Limited, Unrefined & Artist`,
        maker: 'Dreams Inc.',
        accent: '#E86A7D',
        accentSoft: '#FDECEF',
        accentText: '#A83247',
        emoji: '🍓',
        collectionIds: SONNY_SERIES_IDS,
      },
      {
        id: 'smiski',
        name: 'Smiski',
        subtitle: `${SMISKI_SERIES_IDS.length} Series · Glow-in-the-Dark Mini Figures, HIPPERS & Accessories`,
        maker: 'Dreams Inc.',
        accent: '#7CB342',
        accentSoft: '#F0F8E6',
        accentText: '#466B1F',
        emoji: '💚',
        collectionIds: SMISKI_SERIES_IDS,
      },
      {
        id: 'skullpanda',
        name: 'Skullpanda',
        subtitle: `${SKULLPANDA_SERIES_IDS.length} Series · Blind Boxes, Plush Pendants & Mixed Sets`,
        maker: 'POP MART',
        accent: '#7C65B8',
        accentSoft: '#F1EEFA',
        accentText: '#4D3885',
        emoji: '🌙',
        collectionIds: SKULLPANDA_SERIES_IDS,
      },
      {
        id: 'tinytiny',
        name: 'Tinytiny',
        subtitle: '2 Blind Box Series · Mixed Series · Standalone Figures',
        maker: 'POP MART',
        accent: '#4F94A8',
        accentSoft: '#EAF5F8',
        accentText: '#2A6070',
        emoji: '🔑',
        collectionIds: TINYTINY_SERIES_IDS,
      },
      {
        id: 'sylvanian-families',
        name: 'Sylvanian Families',
        subtitle: `${SYLVANIAN_SERIES_IDS.length} Series · Main, Kuji, Lotteries, Bags & Boxes`,
        maker: 'Epoch',
        accent: '#639A67',
        accentSoft: '#EDF6EE',
        accentText: '#356338',
        emoji: '🌼',
        collectionIds: SYLVANIAN_SERIES_IDS,
      },
      {
        id: 'zsiga',
        name: 'Zsiga',
        subtitle: `${ZSIGA_SERIES_IDS.length} Series · Blind Boxes, Mixed Sets & Standalone Figures`,
        maker: 'POP MART',
        accent: '#C97B63',
        accentSoft: '#FAF0EC',
        accentText: '#874532',
        emoji: '🦊',
        collectionIds: ZSIGA_SERIES_IDS,
      },
      {
        id: 'jellycat',
        name: 'Jellycat',
        subtitle: `${JELLYCAT_SERIES_IDS.length} Series · Amuseables, Bashful, Bears, Dragons & More`,
        maker: 'Jellycat London',
        accent: '#5C85B8',
        accentSoft: '#ECF2FA',
        accentText: '#315482',
        emoji: '🥐',
        collectionIds: JELLYCAT_SERIES_IDS,
      },
      {
        id: 'pokemon-tcg',
        name: 'Pokémon TCG',
        subtitle: `${POKEMON_SETS.length} Sets · ${POKEMON_TOTAL_GM_CARDS.toLocaleString()} Grand Master Cards`,
        maker: 'The Pokémon Company',
        accent: '#D94862',
        accentSoft: '#FDECEF',
        accentText: '#8F2237',
        emoji: '⚡',
        collectionIds: POKEMON_SERIES_IDS,
      },
    ]);

    replaceArray(COLLECTIONS, [
      ...sonnyAngel.collections,
      ...smiski.collections,
      ...skullpanda.collections,
      ...tinytiny.collections,
      ...sylvanian.collections,
      ...zsiga.collections,
      ...jellycat.collections,
      ...POKEMON_SETS,
    ]);

    replaceArray(DEFAULT_ITEMS, [
      ...sonnyAngel.items,
      ...smiski.items,
      ...skullpanda.items,
      ...tinytiny.items,
      ...sylvanian.items,
      ...zsiga.items,
      ...jellycat.items,
      ...pokemonTcg.items,
    ]);
  })();

  return loadedPromise;
}
