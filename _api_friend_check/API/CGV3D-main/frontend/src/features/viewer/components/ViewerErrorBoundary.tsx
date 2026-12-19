import React from "react";

interface ViewerErrorBoundaryProps {
  readonly children: React.ReactNode;
  readonly onReset?: (() => void) | undefined;
}

interface ViewerErrorBoundaryState {
  readonly hasError: boolean;
  readonly message: string;
}

export class ViewerErrorBoundary extends React.Component<
  ViewerErrorBoundaryProps,
  ViewerErrorBoundaryState
> {
  constructor(props: ViewerErrorBoundaryProps) {
    super(props);
    this.state = { hasError: false, message: "" };
  }

  static getDerivedStateFromError(error: unknown): ViewerErrorBoundaryState {
    const message =
      error instanceof Error
        ? error.message
        : "3D scene encountered an unexpected rendering error.";
    return { hasError: true, message };
  }

  private handleRecover = () => {
    this.setState({ hasError: false, message: "" });
    this.props.onReset?.();
  };

  override render(): React.ReactNode {
    if (this.state.hasError) {
      return (
        <div role="alert" className="viewer-fallback-box">
          <h3>3D Viewport Error Recovery</h3>
          <p>{this.state.message}</p>
          <button
            type="button"
            className="primary-btn"
            onClick={this.handleRecover}
          >
            Reinitialize 3D Viewport
          </button>
        </div>
      );
    }
    return this.props.children;
  }
}
