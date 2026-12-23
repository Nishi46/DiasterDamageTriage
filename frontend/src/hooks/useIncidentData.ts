import { keepPreviousData, useInfiniteQuery, useQuery } from '@tanstack/react-query'
import { useMemo } from 'react'
import { listIncidents, mapIncidents } from '../api/incidents'
import { DEFAULT_ERROR_MESSAGE } from '../lib/api'
import type { IncidentFilter, IncidentListItem, IncidentMapPoint } from '../types/incident'

export const INCIDENT_PAGE_SIZE = 50

// WEEK-1 STAND-IN FOR THE LIVE STREAM. Both queries poll on this interval until W2's useIncidentStream
// (plan tasks 30, 31, 45) invalidates them from `GET /api/v1/stream`. W2 deletes this constant and the two
// `refetchInterval` options below; nothing else polls.
export const INCIDENT_REFETCH_MS = 5_000

export const incidentKeys = {
  all: ['incidents'] as const,
  list: (filter: IncidentFilter) => ['incidents', 'list', filter] as const,
  map: (filter: IncidentFilter) => ['incidents', 'map', filter] as const,
}

export type DataStatus = 'loading' | 'ready' | 'error'

export interface IncidentListData {
  status: DataStatus
  items: IncidentListItem[]
  total: number
  hasMore: boolean
  loadingMore: boolean
  errorMessage: string | null
  lastSuccessAt: number | null
  showMore: () => void
  retry: () => void
}

export interface IncidentMapData {
  status: DataStatus
  points: IncidentMapPoint[]
  truncated: boolean
}

function messageOf(error: unknown): string {
  return error instanceof Error && error.message ? error.message : DEFAULT_ERROR_MESSAGE
}

function statusOf(query: { isPending: boolean; isError: boolean }): DataStatus {
  if (query.isPending && !query.isError) return 'loading'
  return query.isError ? 'error' : 'ready'
}

// The ranked list (pages of 50, flattened and deduped by id) and the map points for one filter.
export function useIncidentData(filter: IncidentFilter): { list: IncidentListData; map: IncidentMapData } {
  const listQuery = useInfiniteQuery({
    queryKey: incidentKeys.list(filter),
    queryFn: ({ pageParam, signal }) => listIncidents({ filter, offset: pageParam, limit: INCIDENT_PAGE_SIZE }, signal),
    initialPageParam: 0,
    getNextPageParam: (last) => (last.hasMore ? last.offset + last.limit : undefined),
    placeholderData: keepPreviousData,
    refetchInterval: INCIDENT_REFETCH_MS,
  })

  const mapQuery = useQuery({
    queryKey: incidentKeys.map(filter),
    queryFn: ({ signal }) => mapIncidents({ filter }, signal),
    placeholderData: keepPreviousData,
    refetchInterval: INCIDENT_REFETCH_MS,
  })

  const pages = listQuery.data?.pages
  const items = useMemo(() => {
    // Offset pages can shift between requests during a storm; show each incident once.
    const seen = new Set<string>()
    return (pages ?? []).flatMap((page) => page.items ?? []).filter((item) => !seen.has(item.id) && seen.add(item.id))
  }, [pages])

  const lastPage = pages?.at(-1)
  const { fetchNextPage, refetch: refetchList } = listQuery
  const { refetch: refetchMap } = mapQuery

  return {
    list: {
      status: statusOf(listQuery),
      items,
      total: pages?.[0]?.total ?? 0,
      hasMore: lastPage?.hasMore ?? false,
      loadingMore: listQuery.isFetchingNextPage,
      errorMessage: listQuery.isError ? messageOf(listQuery.error) : null,
      lastSuccessAt: listQuery.dataUpdatedAt || null,
      showMore: () => void fetchNextPage(),
      retry: () => {
        void refetchList()
        void refetchMap()
      },
    },
    map: {
      status: statusOf(mapQuery),
      points: mapQuery.data?.items ?? [],
      truncated: mapQuery.data?.truncated ?? false,
    },
  }
}
