"""Report pages in tab order. Add a page by writing a module with a PAGE and listing it here."""
from dashboard.pages import asset_changes, portfolio_review, risk_decomposition

PAGES = [portfolio_review.PAGE, asset_changes.PAGE, risk_decomposition.PAGE]
