import { QueryClientProvider } from '@tanstack/react-query'
import { useState } from 'react'
import { Route, Routes } from 'react-router'
import { AppConfigProvider } from '../../lib/config/AppConfigProvider'
import NotFoundPage from '../NotFoundPage'
import DispatchPage from './DispatchPage'
import IncidentPage from './IncidentPage'
import LoginPage from './LoginPage'
import { createDispatchQueryClient } from './queryClient'
import { RequireSession } from './RequireSession'
import WorkOrderPage from './WorkOrderPage'

// Everything under /dispatch/*. The router lazy-loads this module, so residents on /report never download it;
// MapLibre loads later still, only when the map mounts.
export default function DispatchRoutes() {
  const [queryClient] = useState(createDispatchQueryClient)
  return (
    <QueryClientProvider client={queryClient}>
      <AppConfigProvider>
        <Routes>
          <Route path="login" element={<LoginPage />} />
          <Route
            index
            element={
              <RequireSession>
                <DispatchPage />
              </RequireSession>
            }
          />
          <Route
            path="incident"
            element={
              <RequireSession>
                <IncidentPage />
              </RequireSession>
            }
          />
          <Route
            path="work-order"
            element={
              <RequireSession>
                <WorkOrderPage />
              </RequireSession>
            }
          />
          <Route path="*" element={<NotFoundPage />} />
        </Routes>
      </AppConfigProvider>
    </QueryClientProvider>
  )
}
