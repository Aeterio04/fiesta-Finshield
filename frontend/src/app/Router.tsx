import { Suspense, lazy } from "react";
import { Navigate, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import { EmptyState } from "@/components/ui/EmptyState";
import { Skeleton } from "@/components/ui/Skeleton";
import { RouteErrorBoundary } from "./ErrorBoundary";
import { RoleRouteGuard } from "./RoleRouteGuard";
import { Shell } from "./Shell";

const OverviewPage = lazy(() => import("@/features/overview/OverviewPage"));
const AlertsPage = lazy(() => import("@/features/alerts/AlertsPage"));
const AlertDetailPage = lazy(() => import("@/features/alerts/AlertDetailPage"));
const NetworkPage = lazy(() => import("@/features/network/NetworkPage"));
const ModelsPage = lazy(() => import("@/features/models/ModelsPage"));
const PrivacyPage = lazy(() => import("@/features/privacy/PrivacyPage"));
const TypologyPage = lazy(() => import("@/features/typology/TypologyPage"));
const LiveRunPage = lazy(() => import("@/features/live/LiveRunPage"));
const ComponentsGalleryPage = lazy(() => import("@/features/dev/ComponentsGalleryPage"));

function PageFallback() {
  return (
    <div className="space-y-4">
      <Skeleton className="h-7 w-48" />
      <Skeleton className="h-4 w-80" />
    </div>
  );
}

function NotFoundPage() {
  const navigate = useNavigate();
  return (
    <div className="space-y-4">
      <h1 id="page-heading" tabIndex={-1} className="type-page text-ink outline-none">
        Page not found
      </h1>
      <EmptyState
        title="Page not found"
        description="The requested route does not exist in FinShield."
        actionLabel="Back to Overview"
        onAction={() => navigate("/")}
      />
    </div>
  );
}

export function AppRoutes() {
  const location = useLocation();
  return (
    <Shell>
      <RouteErrorBoundary routeKey={location.pathname}>
        <Suspense fallback={<PageFallback />}>
          <Routes>
            <Route
              path="/"
              element={
                <RoleRouteGuard page="overview">
                  <OverviewPage />
                </RoleRouteGuard>
              }
            />
            <Route
              path="/alerts"
              element={
                <RoleRouteGuard page="alerts">
                  <AlertsPage />
                </RoleRouteGuard>
              }
            />
            <Route
              path="/alerts/:id"
              element={
                <RoleRouteGuard page="alerts">
                  <AlertDetailPage />
                </RoleRouteGuard>
              }
            />
            <Route
              path="/network"
              element={
                <RoleRouteGuard page="network">
                  <NetworkPage />
                </RoleRouteGuard>
              }
            />
            <Route
              path="/models"
              element={
                <RoleRouteGuard page="models">
                  <ModelsPage />
                </RoleRouteGuard>
              }
            />
            <Route
              path="/privacy"
              element={
                <RoleRouteGuard page="privacy">
                  <PrivacyPage />
                </RoleRouteGuard>
              }
            />
            <Route
              path="/typology"
              element={
                <RoleRouteGuard page="typology">
                  <TypologyPage />
                </RoleRouteGuard>
              }
            />
            <Route
              path="/live"
              element={
                <RoleRouteGuard page="live">
                  <LiveRunPage />
                </RoleRouteGuard>
              }
            />
            {import.meta.env.DEV ? (
              <Route path="/dev/components" element={<ComponentsGalleryPage />} />
            ) : (
              <Route path="/dev/components" element={<Navigate to="/" replace />} />
            )}
            <Route path="*" element={<NotFoundPage />} />
          </Routes>
        </Suspense>
      </RouteErrorBoundary>
    </Shell>
  );
}
