import React from "react";
import { ErrorState } from "@/components/ui/ErrorState";

interface ErrorBoundaryState {
  hasError: boolean;
  message: string;
}

export class RouteErrorBoundary extends React.Component<
  { children: React.ReactNode; routeKey: string },
  ErrorBoundaryState
> {
  constructor(props: { children: React.ReactNode; routeKey: string }) {
    super(props);
    this.state = { hasError: false, message: "" };
  }

  static getDerivedStateFromError(error: Error): ErrorBoundaryState {
    return {
      hasError: true,
      message: error.message || "Unexpected rendering failure.",
    };
  }

  componentDidUpdate(prevProps: { routeKey: string }): void {
    if (prevProps.routeKey !== this.props.routeKey && this.state.hasError) {
      this.setState({ hasError: false, message: "" });
    }
  }

  render() {
    if (this.state.hasError) {
      return (
        <ErrorState
          title="Page failed to render"
          description={this.state.message}
          actionLabel="Try again"
          onRetry={() => this.setState({ hasError: false, message: "" })}
        />
      );
    }
    return this.props.children;
  }
}
