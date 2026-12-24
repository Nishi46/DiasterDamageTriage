import { keepPreviousData, useInfiniteQuery, useQuery } from '@tanstack/react-query'
import { useMemo } from 'react'
import { listIncidents, mapIncidents } from '../api/incidents'
import { DEFAULT_ERROR_MESSAGE } from '../lib/api'
import type { IncidentFilter, IncidentListItem, IncidentMapPoint } from '../types/incident'

export const INCIDENT_PAGE_SIZE = 50

// The live stream (useIncidentStream) drives refreshes. Only while it is Offline do both queries poll on this
// interval, so the screen keeps moving when the stream can't connect but plain requests can.
export const INCIDENT_FALLBACK_POLL_MS = 5_000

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
  // Loaded pages: grows on Show more, which the held list treats as the dispatcher's own request.
  pageCount: number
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

export interface IncidentDataOptions {
  // Poll both queries on this interval; false (the default) leaves refreshes to the stream.
  pollMs?: number | false
}

// The ranked list (pages of 50, flattened and deduped by id) and the map points for one filter.
export function useIncidentData(
  filter: IncidentFilter,
  { pollMs = false }: IncidentDataOptions = {},
): { list: IncidentListData; map: IncidentMapData } {
  const listQuery = useInfiniteQuery({
    queryKey: incidentKeys.list(filter),
    queryFn: ({ pageParam, signal }) => listIncidents({ filter, offset: pageParam, limit: INCIDENT_PAGE_SIZE }, signal),
    initialPageParam: 0,
    getNextPageParam: (last) => (last.hasMore ? last.offset + last.limit : undefined),
    placeholderData: keepPreviousData,
    refetchInterval: pollMs,
  })

  const mapQuery = useQuery({
    queryKey: incidentKeys.map(filter),
    queryFn: ({ signal }) => mapIncidents({ filter }, signal),
    placeholderData: keepPreviousData,
    refetchInterval: pollMs,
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
      pageCount: pages?.length ?? 0,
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
