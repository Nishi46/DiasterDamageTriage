import { Navigate, createBrowserRouter, type RouteObject } from 'react-router'
import HealthPage from './pages/HealthPage'
import NotFoundPage from './routes/NotFoundPage'

// Route elements are lazy so each audience downloads only its own screens.
export const routes: RouteObject[] = [
  { path: '/', element: <Navigate to="/report" replace /> },
  {
    path: '/report',
    lazy: async () => ({ Component: (await import('./routes/report/ReportPage')).default }),
  },
  {
    // Feature 4's nested routes (/dispatch, /dispatch/login; Features 7 and 8 add more), with MapLibre inside.
    path: '/dispatch/*',
    lazy: async () => ({ Component: (await import('./routes/dispatch/DispatchRoutes')).default }),
  },
  { path: '/health', element: <HealthPage /> },
  { path: '*', element: <NotFoundPage /> },
]

export function createAppRouter() {
  return createBrowserRouter(routes)
}
