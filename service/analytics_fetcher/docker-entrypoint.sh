#!/bin/sh
set -e

echo "==> Checking Python environment..."
python -V
echo "==> Python path: $PYTHONPATH"
echo "==> Installed packages:"
pip list

echo "==> Testing package installation..."
if python -c "import analytics_fetcher; print('Package analytics_fetcher found')" 2>/dev/null; then
    echo "==> Package analytics_fetcher found"
else
    echo "==> ERROR: Package analytics_fetcher not found"
    exit 1
fi

echo "==> Starting service..."
exec "$@"
