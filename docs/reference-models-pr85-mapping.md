# Frontend PR #85 preset mapping

[Source catalog](https://github.com/angustino88/beauty/pull/85) at 9c3295c. The 94 original models remain available. The 55 additions comprise 18 shells, 15 rack devices, 14 facility units, five computers and three boards. No cabinet includes a fixed layout of mounted equipment.

For composition rows, choose a shell by width, depth and U count. Use the placement API for the listed equipment. Power and cooling accessories remain separate. Mappings describe visual substitutes only. In particular the CAN breakout represents the serial breakout form factor and the USB-PD analyzer represents the protocol analyzer enclosure.

| Family | Preset | Reference key | Decision and reason |
| --- | --- | --- | --- |
| Cabinet | compute | `rack-server` | Compose with an empty shell so placements control the layout. |
| Cabinet | gpu | `gpu-server` | Compose with an empty shell so placements control the layout. |
| Cabinet | blade | `blade-chassis` | Compose with an empty shell so placements control the layout. |
| Cabinet | storage | `disk-enclosure` | Compose with an empty shell so placements control the layout. |
| Cabinet | network | `network-switch` | Compose with an empty shell so placements control the layout. |
| Cabinet | fiber | `fiber-patch-panel` | Compose with an empty shell so placements control the layout. |
| Cabinet | ups | `modular-ups` | Standalone facility enclosure. |
| Cabinet | pdu | `power-distribution-cabinet` | Standalone facility enclosure. |
| Cabinet | cooling | `in-row-cooler` | Standalone facility enclosure. |
| Cabinet | liquid | `liquid-cooling-cdu` | Standalone facility enclosure. |
| Cabinet | edge | `industrial-edge-gateway` | Compose with an empty shell so placements control the layout. |
| Cabinet | kvm | `rack-kvm-console` | Compose with an empty shell so placements control the layout. |
| Cabinet | hpc | `multi-node-chassis` | Compose with an empty shell so placements control the layout. |
| Cabinet | coldplate | `gpu-server` | Compose with an empty shell so placements control the layout. |
| Cabinet | micro | `multi-node-chassis` | Compose with an empty shell so placements control the layout. |
| Cabinet | flash | `nvme-shelf` | Compose with an empty shell so placements control the layout. |
| Cabinet | tape | `tape-library` | Compose with an empty shell so placements control the layout. |
| Cabinet | archive | `tape-library` | Compose with an empty shell so placements control the layout. |
| Cabinet | spine | `spine-switch` | Compose with an empty shell so placements control the layout. |
| Cabinet | dwdm | `dwdm-shelf` | Compose with an empty shell so placements control the layout. |
| Cabinet | copper | `copper-patch-panel` | Compose with an empty shell so placements control the layout. |
| Cabinet | rectifier | `telecom-rectifier` | Standalone facility enclosure. |
| Cabinet | battery | `battery-cabinet` | Standalone facility enclosure. |
| Cabinet | transfer | `automatic-transfer-switch` | Standalone facility enclosure. |
| Cabinet | analyzer | `instrument-stack` | Share one instrument enclosure for both instrument stacks. |
| Cabinet | load | `load-bank` | Standalone facility enclosure. |
| Cabinet | fanwall | `fan-wall` | Standalone facility enclosure. |
| Cabinet | exchanger | `heat-exchanger` | Standalone facility enclosure. |
| Cabinet | manifold | `coolant-manifold` | Standalone facility enclosure. |
| Cabinet | plc | `plc-control-cabinet` | Standalone facility enclosure. |
| Cabinet | scope | `instrument-stack` | Share one instrument enclosure for both instrument stacks. |
| Cabinet | timing | `timing-reference` | Standalone facility enclosure. |
| Rack | server | `rack-server` | Independent chassis with its own mounting height. |
| Rack | gpu | `gpu-server` | Independent chassis with its own mounting height. |
| Rack | node | `multi-node-chassis` | Independent chassis with its own mounting height. |
| Rack | switch | `network-switch` | Reuse the existing equipment model. |
| Rack | optic | `optical-router` | Independent chassis with its own mounting height. |
| Rack | flash | `nvme-shelf` | Independent chassis with its own mounting height. |
| Rack | disk | `disk-enclosure` | Independent chassis with its own mounting height. |
| Rack | rectifier | `rectifier-shelf` | Independent chassis with its own mounting height. |
| Rack | battery | `rack-battery` | Independent chassis with its own mounting height. |
| Rack | scope | `rack-instrument` | Independent chassis with its own mounting height. |
| Lab / PC | mcu | `stm32-nucleo-board` | Reuse the existing equipment model. |
| Lab / PC | fpga | `fpga-development-kit` | Add the missing board form factor. |
| Lab / PC | sbc | `raspberry-pi` | Reuse the existing equipment model. |
| Lab / PC | drive | `motor-control-development-board` | Add the missing board form factor. |
| Lab / PC | imu | `sensor-development-kit` | Add the missing board form factor. |
| Lab / PC | jtag | `segger-jlink` | Reuse the existing equipment model. |
| Lab / PC | logic | `logic-analyzer-debugger` | Reuse the existing equipment model. |
| Lab / PC | can | `usb-can-fd-interface` | Reuse the existing equipment model. |
| Lab / PC | usb | `usb-pd-protocol-analyzer` | Reuse the existing equipment model. |
| Lab / PC | serial | `can-bus-breakout-box` | Reuse the existing equipment model. |
| Lab / PC | dso | `oscilloscope` | Reuse the existing equipment model. |
| Lab / PC | awg | `waveform-generator` | Reuse the existing equipment model. |
| Lab / PC | dmm | `benchtop-instrument` | Reuse the existing equipment model. |
| Lab / PC | spectrum | `rf-signal-analyzer` | Reuse the existing equipment model. |
| Lab / PC | lcr | `lcr-impedance-meter` | Reuse the existing equipment model. |
| Lab / PC | psu | `dc-power-supply` | Reuse the existing equipment model. |
| Lab / PC | eload | `electronic-dc-load` | Reuse the existing equipment model. |
| Lab / PC | smu | `source-measure-unit` | Reuse the existing equipment model. |
| Lab / PC | bms | `battery-cell-simulator` | Reuse the existing equipment model. |
| Lab / PC | hil | `hil-test-rack` | Reuse the existing equipment model. |
| Lab / PC | ultrabook-13 | `laptop-13` | Consolidate by size and case style. |
| Lab / PC | laptop-pro-16 | `workstation-laptop-16` | Consolidate by size and case style. |
| Lab / PC | laptop-mobile-16 | `workstation-laptop-16` | Consolidate by size and case style. |
| Lab / PC | laptop-business-16 | `workstation-laptop-16` | Consolidate by size and case style. |
| Lab / PC | laptop-slim-16 | `workstation-laptop-16` | Consolidate by size and case style. |
| Lab / PC | compact-desktop | `mini-pc` | Consolidate by size and case style. |
| Lab / PC | studio-desktop | `compact-workstation` | Consolidate by size and case style. |
| Lab / PC | mini-tower-pc | `compact-workstation` | Consolidate by size and case style. |
| Lab / PC | sff-pc | `sff-desktop` | Consolidate by size and case style. |
| Lab / PC | micro-pc | `mini-pc` | Consolidate by size and case style. |

## Rack dimensions

New shells use `server-rack-{U}u-600x{depth}` or `network-rack-{U}u-800x{depth}`. Choose 42, 45 or 48 U and depths of 1000, 1070 or 1200 mm. Overall height equals U × 44.45 mm plus a 90 mm plinth and a 90 mm roof, and `asset.extras.labmango_rack` records where the U span starts and ends. The legacy 42U asset retains its original dimensions and SHA-256. The 12U open frame is unchanged.

| Device | U | Depth (mm) |
| --- | ---: | ---: |
| `rack-server` | 2 | 720 |
| `gpu-server` | 4 | 920 |
| `multi-node-chassis` | 4 | 650 |
| `optical-router` | 2 | 500 |
| `nvme-shelf` | 3 | 700 |
| `disk-enclosure` | 4 | 820 |
| `rectifier-shelf` | 2 | 520 |
| `rack-battery` | 3 | 680 |
| `rack-instrument` | 5 | 460 |
| `blade-chassis` | 6 | 850 |
| `tape-library` | 3 | 750 |
| `spine-switch` | 2 | 550 |
| `dwdm-shelf` | 2 | 450 |
| `fiber-patch-panel` | 1 | 250 |
| `copper-patch-panel` | 1 | 180 |

## Future schema requests

Storage v1 keeps side panels static and laptop lids open. A future version could support detachable panels and hinges for non-storage parts such as laptop lids.
