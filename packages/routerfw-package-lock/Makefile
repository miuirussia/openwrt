include $(TOPDIR)/rules.mk

PKG_NAME:=routerfw-package-lock
PKG_VERSION:=1
PKG_RELEASE:=1
PKG_LICENSE:=GPL-2.0-only
PKG_FLAGS:=nonshared
PKG_FILE_DEPENDS:=$(TOPDIR)/.config $(TMP_DIR)/.packageinfo

include $(INCLUDE_DIR)/package.mk

ifneq ($(DUMP),1)
  LOCK_DEPENDS:=$(shell python3 ./depends.py ./packages.list $(TOPDIR)/.config $(TMP_DIR)/.packageinfo || echo ERROR)
  ifneq ($(filter ERROR,$(LOCK_DEPENDS)),)
    $(error Cannot resolve locked package versions)
  endif
endif

define Package/routerfw-package-lock
  SECTION:=base
  CATEGORY:=Base system
  TITLE:=Firmware package version lock
  PKGARCH:=all
  EXTRA_DEPENDS:=$(LOCK_DEPENDS)
endef

define Build/Prepare
	$(INSTALL_DIR) $(PKG_BUILD_DIR)
endef

define Build/Configure
endef

define Build/Compile
endef

define Package/routerfw-package-lock/install
	$(INSTALL_DIR) $(1)
endef

$(eval $(call BuildPackage,routerfw-package-lock))
