Name:           gpt-printer
Version:        @VERSION@
Release:        1
Summary:        Print documents to ChatGPT Desktop
License:        MIT
URL:            https://github.com/alfanick/gpt-printer
BuildArch:      noarch
Requires:       gobject-introspection, systemd, sudo
Requires:       python3 >= 3.11, python3-gobject, python3-cairo, gtk4, gdk-pixbuf2, at-spi2-core
Requires:       cups, cups-client, cups-printerapp, cups-ipptool, cups-filters, poppler-utils

%description
Choose a destination, preview the printed pages and attach a PDF
or PNG images using the signed-in desktop application.

%install
cd "%{project_root}"
bash packaging/install "%{buildroot}"

%files
/usr/bin/gpt-printer
/usr/share/applications/gpt-printer.desktop
/usr/share/gpt-printer
%license /usr/share/licenses/gpt-printer/LICENSE
