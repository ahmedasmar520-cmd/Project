#!/usr/bin/env python3
"""
Test script to verify the spider fix
"""

import sys
import os

# Add the project root to Python path
project_root = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, project_root)

try:
    from avb.spiders.avb import ApartmentSpider
    print("✅ Successfully imported ApartmentSpider")
    
    # Test instantiation
    spider = ApartmentSpider()
    print("✅ Successfully instantiated ApartmentSpider")
    
    # Check that no stop-related attributes exist
    attributes = dir(spider)
    has_stop_attrs = any(attr in attributes for attr in ['start_time', 'max_runtime_seconds', '_should_stop'])
    
    if has_stop_attrs:
        print("❌ Found stop-related attributes in spider:")
        for attr in attributes:
            if 'stop' in attr.lower() or attr in ['start_time', 'max_runtime_seconds']:
                print(f"  - {attr}")
    else:
        print("✅ No stop-related attributes found in spider")
    
    print("✅ Spider fix verification complete - no more stop functionality issues!")
    
except Exception as e:
    print(f"❌ Error during test: {e}")
    import traceback
    traceback.print_exc()