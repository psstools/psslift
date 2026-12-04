// The dual-port RAM example's sources, relative to this directory.
// psslift reads it from here (psslift uvm -f dpram.f); flow.yaml's bench
// task lists the same files, as dv-flow takes no filelist. UVM comes from
// the tools, not from here.
+incdir+tb
rtl/dpram.sv
tb/dpram_if.sv
tb/dpram_tb_pkg.sv
tb/dpram_tb_top.sv
