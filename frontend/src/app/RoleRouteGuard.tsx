import React from "react";
import { useNavigate } from "react-router-dom";
import { EmptyState } from "@/components/ui/EmptyState";
import { type PageKey, useAppRole } from "@/lib/roleStore";

export function RoleRouteGuard({
  page,
  children,
}: {
  page: PageKey;
  children: React.ReactNode;
}) {
  const { canAccessPage, roleOption } = useAppRole();
  const navigate = useNavigate();

  if (!canAccessPage(page)) {
    return (
      <div className="space-y-4">
        <h1 id="page-heading" tabIndex={-1} className="type-page text-ink outline-none">
          Not available for this role
        </h1>
        <EmptyState
          title="Restricted in this view"
          description={`${roleOption.label} does not have permission to open this view.`}
          actionLabel="Back to Overview"
          onAction={() => navigate("/")}
        />
      </div>
    );
  }

  return <>{children}</>;
}
