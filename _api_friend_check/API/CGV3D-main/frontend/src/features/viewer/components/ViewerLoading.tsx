import React from "react";

export function ViewerLoading({
  label = "Initializing 3D Auditorium Engine...",
}: {
  readonly label?: string;
}): React.JSX.Element {
  return (
    <div role="status" className="viewer-loading-overlay">
      <span>{label}</span>
    </div>
  );
}
