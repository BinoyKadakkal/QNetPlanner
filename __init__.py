def classFactory(iface):
    from .NetSense import NetSense
    return NetSense(iface)

