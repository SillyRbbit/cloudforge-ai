export function Brand({ dashboard = false }: { dashboard?: boolean }) {
  const contents = <><span className="brand-mark" aria-hidden="true">C</span><span>CloudForge <em>AI LEARNING WORKSPACE</em></span></>;
  return dashboard
    ? <a className="brand" href="#dashboard" aria-label="CloudForge dashboard">{contents}</a>
    : <div className="brand">{contents}</div>;
}
