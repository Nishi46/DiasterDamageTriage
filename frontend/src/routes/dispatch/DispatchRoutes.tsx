import { QueryClientProvider } from '@tanstack/react-query'
import { useState } from 'react'
import { Route, Routes } from 'react-router'
import { AppConfigProvider } from '../../lib/config/AppConfigProvider'
import NotFoundPage from '../NotFoundPage'
import DispatchPage from './DispatchPage'
import LoginPage from './LoginPage'
import { createDispatchQueryClient } from './queryClient'
import { RequireSession } from './RequireSession'

// Everything under /dispatch/*. The router lazy-loads this module, so residents on /report never download it;
// MapLibre loads later still, only when the map mounts. Feature 7 adds `incident`, Feature 8 `work-order`.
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
          <Route path="*" element={<NotFoundPage />} />
        </Routes>
      </AppConfigProvider>
    </QueryClientProvider>
  )
}
