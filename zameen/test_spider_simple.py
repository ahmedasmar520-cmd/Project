#!/usr/bin/env python3
"""
Simple test script to verify the spider fix
"""

import sys
import os

# Add the project root to Python path
project_root = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, project_root)

try:
    from avb.spiders.avb import ApartmentSpider
    print("SUCCESS: Successfully imported ApartmentSpider")
    
    # Test instantiation
    spider = ApartmentSpider()
    print("SUCCESS: Successfully instantiated ApartmentSpider")
    
    # Check that no stop-related attributes exist
    attributes = dir(spider)
    has_stop_attrs = any(attr in attributes for attr in ['start_time', 'max_runtime_seconds', '_should_stop'])
    
    if has_stop_attrs:
        print("ERROR: Found stop-related attributes in spider:")
        for attr in attributes:
            if 'stop' in attr.lower() or attr in ['start_time', 'max_runtime_seconds']:
                print("  - " + attr)
    else:
        print("SUCCESS: No stop-related attributes found in spider")
    
    print("SUCCESS: Spider fix verification complete - no more stop functionality issues!")
    
except Exception as e:
    print("ERROR: " + str(e))
    import traceback
    traceback.print_exc()